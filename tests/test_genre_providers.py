"""Actual provider wire shapes and pagination/budget boundaries, without live requests."""

from types import SimpleNamespace

import httpx
import pytest

from crate_digger.integrations.beatport.plugin import Beatport, BeatportConfig, genre_terms
from crate_digger.integrations.soundcloud.plugin import SoundCloud, SoundCloudConfig
from crate_digger.integrations.tidal.plugin import Tidal, TidalConfig
from crate_digger.models.tracklist import TrackRef
from crate_digger.providers.provider import LookupBudget, LookupDeferred, LookupUnavailable


def test_beatport_preserves_parent_and_explicit_specificity():
    terms = genre_terms(
        {"genre": {"id": 5, "name": "House"}, "sub_genre": {"id": 6, "name": "Tech House"}}
    )
    assert terms[0].name == "House" and not terms[0].specific
    assert terms[1].name == "Tech House" and terms[1].parent == "House" and terms[1].specific


def test_territory_restriction_is_unavailable_instead_of_invalid_credentials(monkeypatch):
    provider = Beatport(
        BeatportConfig(),
        transport=httpx.MockTransport(
            lambda req: httpx.Response(403, json={"detail": "Territory Restricted."})
        ),
    )
    monkeypatch.setattr(provider.auth, "token", lambda *args, **kwargs: "fixture")
    with pytest.raises(LookupUnavailable, match="territory"):
        provider.track_genres("42", LookupBudget(1))


def test_missing_source_link_is_a_confirmed_miss_and_duplicate_references_are_not_requested(
    monkeypatch,
):
    calls = []

    def request(req):
        calls.append(req)
        return httpx.Response(200, json={"success": False, "noLinkFound": True})

    provider = SoundCloud(SoundCloudConfig(), httpx.MockTransport(request))
    monkeypatch.setattr(provider.uploads, "search", lambda *args: None)
    references = [
        {"source": "1001tracklists", "reference": "123", "source_url": "https://test/one"},
        {"source": "1001tracklists", "reference": "123", "source_url": "https://test/two"},
    ]
    budget = LookupBudget(1)
    assert provider.resolve(TrackRef("Artist", "Song"), references, budget) is None
    assert len(calls) == budget.used == 1


def tidal(monkeypatch, handler):
    provider = Tidal(TidalConfig(), httpx.MockTransport(handler))
    session = SimpleNamespace(
        country_code="AU", token_type="Bearer", access_token="old", refresh_token="refresh"
    )
    monkeypatch.setattr(provider, "session", lambda **kwargs: session)
    return provider, session


def page(genre, next_page=None):
    return {
        "data": [{"type": "genres", "id": genre}],
        "included": [
            {"type": "genres", "id": genre, "attributes": {"genreName": "Genre " + genre}}
        ],
        "links": {"next": {"href": next_page} if next_page else None},
    }


def test_tidal_all_pages_count_and_incomplete_result_is_not_returned(monkeypatch):
    calls = []

    def request(req):
        calls.append(req)
        assert req.headers["accept"] == "application/vnd.api+json"
        assert "page[limit]" not in req.url.params
        if "page[cursor]" in req.url.params:
            return httpx.Response(200, json=page("2"))
        return httpx.Response(
            200, json=page("1", "?page%5Bcursor%5D=next&include=genres&countryCode=AU")
        )

    provider, _ = tidal(monkeypatch, request)
    assert [g.name for g in provider.track_genres("42", LookupBudget(2))] == ["Genre 1", "Genre 2"]
    assert len(calls) == 2
    calls.clear()
    with pytest.raises(LookupDeferred):
        provider.track_genres("42", LookupBudget(1))
    assert len(calls) == 1


@pytest.mark.parametrize("name", [None, "", "   ", 42])
def test_tidal_incomplete_genre_name_is_not_returned(monkeypatch, name):
    body = page("3")
    body["included"][0]["attributes"] = {"genreName": name}
    provider, _ = tidal(monkeypatch, lambda req: httpx.Response(200, json=body))
    with pytest.raises(ValueError, match="Incomplete provider genre name"):
        provider.track_genres("42", LookupBudget(1))


@pytest.mark.parametrize("next_page", ["https://wrong.test/genres", "?page%5Bcursor%5D=repeat"])
def test_tidal_rejects_foreign_or_looping_pagination(monkeypatch, next_page):
    provider, _ = tidal(monkeypatch, lambda req: httpx.Response(200, json=page("1", next_page)))
    with pytest.raises(ValueError, match="pagination"):
        provider.track_genres("42", LookupBudget(5))


def test_tidal_401_refresh_and_retry_each_consume_allowance(monkeypatch):
    def request(req):
        return (
            httpx.Response(200, json=page("1"))
            if req.headers["authorization"] == "Bearer fresh"
            else httpx.Response(401)
        )

    provider, session = tidal(monkeypatch, request)

    def refresh(token):
        session.access_token = "fresh"
        return True

    session.token_refresh = refresh
    budget = LookupBudget(3)
    assert provider.track_genres("42", budget)[0].name == "Genre 1"
    assert budget.used == 3


def test_soundcloud_lookup_uses_verified_id_and_never_upload_parser(monkeypatch):
    calls = []

    def request(req):
        calls.append(req)
        return httpx.Response(200, json={"id": 42, "genre": "UKG"})

    provider = SoundCloud(SoundCloudConfig(), httpx.MockTransport(request))
    provider.uploads.client_id = "public-id"
    monkeypatch.setattr(
        provider.uploads.parser,
        "parse",
        lambda *args: pytest.fail("Genre metadata must not parse upload names"),
    )
    budget = LookupBudget(1)
    assert provider.track_genres("42", budget)[0].name == "UKG"
    assert len(calls) == budget.used == 1


def test_auth_session_setup_counts_actual_sdk_http_requests():
    from crate_digger.integrations.tidal.genres import budgeted_auth

    calls = []
    session = SimpleNamespace(
        request_session=SimpleNamespace(send=lambda *args, **kwargs: calls.append(True))
    )
    budget = LookupBudget(1)
    original = session.request_session.send
    with budgeted_auth(session, budget):
        session.request_session.send("one")
        with pytest.raises(LookupDeferred):
            session.request_session.send("two")
    assert session.request_session.send is original and budget.used == len(calls) == 1
