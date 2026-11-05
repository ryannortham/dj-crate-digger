from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from conftest import add_set, cache_assessments

from crate_digger.app.config import AppConfig
from crate_digger.app.services import Services
from crate_digger.integrations import REGISTRY
from crate_digger.integrations.tidal.plugin import Tidal, TidalConfig, track_candidate
from crate_digger.models.tracklist import TrackRef
from crate_digger.providers.matching import best_match, version_credits_match
from crate_digger.providers.provider import Candidate, LookupBudget, Provider


def test_connection_status_uses_the_saved_session_without_network(tmp_path, monkeypatch):
    path = tmp_path / "session.json"
    provider = Tidal(TidalConfig(session_path=path, enabled=False))
    monkeypatch.setattr(provider, "session", lambda: pytest.fail("Status must stay local"))
    assert not provider.connection_status()["connected"]
    path.write_text(json.dumps({"refresh_token": {"data": "private-refresh"}}))
    assert provider.connection_status()["connected"]
    path.write_text("invalid session")
    assert not provider.connection_status()["connected"]


def test_remix_credits_must_match() -> None:
    assert version_credits_match("Track (Artist B Remix)", "Track - Artist B Remix")
    assert not version_credits_match("Track (Artist B Remix)", "Track - Original Mix")
    assert version_credits_match("Track", "Track - Extended Mix")


def test_tidal_search_turns_results_into_candidates(monkeypatch) -> None:
    found = SimpleNamespace(
        id=7, name="Losing It", version="Extended Mix", artists=[SimpleNamespace(name="FISHER")]
    )
    session = SimpleNamespace(search=lambda query, models, limit: {"tracks": [found, found]})
    tidal = Tidal(TidalConfig())
    monkeypatch.setattr(tidal, "session", lambda: session)

    [candidate] = tidal.search(TrackRef("FISHER", "Losing It"))

    assert candidate == Candidate(
        "7",
        "https://tidal.com/browse/track/7",
        "Losing It",
        ["FISHER"],
        "Extended Mix",
        embed_url="https://embed.tidal.com/tracks/7",
        provenance={"catalogue_name": "Losing It", "catalogue_version": "Extended Mix"},
    )
    assert best_match([candidate], "FISHER", "Losing It")[1] == 100


class StoreConfig(TidalConfig):
    pass


def test_login_replaces_the_session_atomically(tmp_path, monkeypatch):
    path = tmp_path / "session.json"
    path.write_text("previous session")

    def save(temporary):
        assert temporary != path
        assert path.read_text() == "previous session"
        temporary.write_text("new session")

    session = SimpleNamespace(
        get_link_login=lambda: SimpleNamespace(
            verification_uri_complete="login.test/code",
            user_code="CODE",
            expires_in=60,
            device_code="device",
            interval=1,
        ),
        config=SimpleNamespace(
            api_oauth2_token="https://token.test", client_id="client", client_secret="secret"
        ),
        request_session=SimpleNamespace(
            post=lambda *args, **kwargs: SimpleNamespace(ok=True, json=lambda: {})
        ),
        process_auth_token=lambda payload, is_pkce_token: True,
        save_session_to_file=save,
        check_login=lambda: True,
    )
    monkeypatch.setattr("tidalapi.Session", lambda: session)
    assert Tidal(TidalConfig(session_path=path)).login(lambda _: None)["logged_in"]
    assert path.read_text() == "new session"
    assert path.stat().st_mode & 0o777 == 0o600
    assert list(tmp_path.iterdir()) == [path]


class Store(Provider):
    """A catalogue provider registered only in tests."""

    name = "store"
    label = "Record Store"
    config_model = StoreConfig
    searches: list[str] = []

    def search(self, track: TrackRef) -> list[Candidate]:
        self.searches.append(track.artist)
        return [
            Candidate(
                f"s-{track.artist}",
                f"https://store.test/{track.artist}",
                track.title,
                [track.artist],
            )
        ]


@pytest.fixture
def store(monkeypatch) -> type[Store]:
    monkeypatch.setitem(REGISTRY.plugins, ("provider", "store"), Store)
    monkeypatch.setattr(Store, "searches", [])
    tidal_searches: list[str] = []

    def tidal_search(self, track: TrackRef) -> list[Candidate]:
        tidal_searches.append(track.artist)
        return [
            Candidate(
                f"t-{track.artist}",
                f"https://tidal.test/{track.artist}",
                track.title,
                [track.artist],
            )
        ]

    monkeypatch.setattr(Tidal, "search", tidal_search)
    monkeypatch.setattr(
        Tidal, "search_artwork", lambda self, track, budget: tidal_search(self, track)
    )
    monkeypatch.setattr(Tidal, "person_artwork", lambda self, name, budget: None)
    monkeypatch.setattr(Store, "tidal_searches", tidal_searches, raising=False)
    return Store


def services(tmp_path: Path, tracks: int = 3, **providers: dict) -> Services:
    config = {
        "database": {"path": str(tmp_path / "db.sqlite")},
        "providers": {"tidal": {"queue_tracks": 2}, "store": {"queue_tracks": 3}} | providers,
    }
    app = Services(AppConfig.model_validate(config))
    if tracks:
        names = [f"Artist {index} - Track" for index in range(tracks)]
        add_set(app.db, "https://example.test/1", ["DJ"], names)
    cache_assessments(app)
    return app


def test_links_match_every_enabled_provider_over_its_top_tracks(tmp_path, store) -> None:
    app = services(tmp_path)

    result = app.links_match()

    assert {name: p["checked"] for name, p in result["providers"].items()} == {
        "tidal": 2,
        "store": 3,
    }
    assert len(store.tidal_searches) == 2 and len(store.searches) == 3
    top = app.queue_list()["items"][0]
    assert [link["label"] for link in top["links"]] == ["Tidal", "Record Store"]
    assert app.links_match()["providers"]["tidal"]["checked"] == 0


def test_a_disabled_provider_keeps_its_links_hidden_until_enabled(tmp_path, store) -> None:
    services(tmp_path).links_match()
    store.searches.clear()

    hidden = services(tmp_path, tracks=0, store={"enabled": False})
    shown = services(tmp_path, tracks=0)

    def labels(app: Services) -> list[str]:
        facts = app.tracks_show(app.queue_list()["items"][0]["track_id"])["facts"]
        return [link["label"] for link in facts["links"]]

    assert labels(hidden) == ["Tidal"]
    assert [i["name"] for i in hidden.integrations_list() if i["enabled"]][-1] == "tidal"
    assert labels(shown) == ["Tidal", "Record Store"] and store.searches == []


def test_each_provider_gets_a_prefix_of_the_same_current_ranking(tmp_path, store) -> None:
    app = services(tmp_path, tracks=30, tidal={"queue_tracks": 10}, store={"queue_tracks": 20})

    result = app.links_match()

    def queue(size: int) -> list[str]:
        return [item["artist"] for item in app.queue_list(size)["items"]]

    # Provider limits never change recommendation order.
    assert queue(10) == queue(20)[:10]
    assert result["providers"]["tidal"]["checked"] == 10
    assert sorted(store.tidal_searches) == sorted(queue(10))
    assert sorted(store.searches) == sorted(queue(20))


@pytest.mark.parametrize(
    ("name", "version", "title", "expected_version"),
    [
        (" Battle Axe VIP ", "", "Battle Axe (VIP)", ""),
        ("Billie (Loving Arms)", "Loving Arms", "Billie (Loving Arms)", ""),
        ("Body Drop (Won't Stop)", "Won't Stop", "Body Drop (Won't Stop)", ""),
        ("Track", "Artist B Remix", "Track", "Artist B Remix"),
        ("Track (Artist B Remix)", "Artist B Remix", "Track (Artist B Remix)", "Artist B Remix"),
        ("Restart", "art", "Restart", "art"),
        ("Track Part One", "Part Two", "Track Part One", "Part Two"),
    ],
)
def test_tidal_metadata_preserves_versions(name, version, title, expected_version):
    row = SimpleNamespace(id=7, name=name, version=version, artists=[SimpleNamespace(name="A")])
    value = track_candidate(row)
    assert (value.title, value.version) == (title, expected_version)
    assert value.provenance == {"catalogue_name": name, "catalogue_version": version}
    if title == "Battle Axe (VIP)":
        assert best_match([value], "A", "Battle Axe (VIP)")[1] == 100
        assert best_match([value], "A", "Battle Axe") is None


def test_tidal_exact_match_uses_only_one_budgeted_query(monkeypatch):
    calls = []
    row = SimpleNamespace(id=7, name="Track VIP", artists=[SimpleNamespace(name="Artist")])

    def search(query, **kwargs):
        calls.append(query)
        return {"tracks": [row]}

    tidal = Tidal(TidalConfig())
    monkeypatch.setattr(tidal, "session", lambda: SimpleNamespace(search=search))
    budget = LookupBudget(1)
    found = tidal.search_artwork(TrackRef("Artist", "Track (VIP)"), budget)
    assert len(calls) == 1
    assert best_match(found, "Artist", "Track (VIP)")[1] == 100
    assert budget.used == 1


@pytest.mark.parametrize("partial", [False, True])
def test_tidal_continues_for_inexact_or_partial_collaboration(monkeypatch, partial):
    calls = []
    artist = "Artist A & Artist B"

    def search(query, **kwargs):
        calls.append(query)
        names = ["Artist A"] if partial and len(calls) == 1 else ["Artist A", "Artist B"]
        title = "Track" if partial or len(calls) > 1 else "Different Track"
        return {
            "tracks": [
                SimpleNamespace(
                    id=len(calls), name=title, artists=[SimpleNamespace(name=n) for n in names]
                )
            ]
        }

    tidal = Tidal(TidalConfig())
    monkeypatch.setattr(tidal, "session", lambda: SimpleNamespace(search=search))
    found = tidal.search_artwork(TrackRef(artist, "Track"), LookupBudget(10))
    assert len(calls) == 2
    assert found[-1].artists == ["Artist A", "Artist B"]
    assert best_match([found[-1]], artist, "Track")[1] == 100


def test_download_session_keeps_refresh_credentials_with_provider(monkeypatch):
    provider = Tidal(TidalConfig())
    session = SimpleNamespace(
        access_token="access",
        refresh_token="private-refresh",
        user=SimpleNamespace(id=42),
    )
    monkeypatch.setattr(provider, "session", lambda: session)
    assert provider.download_session() == {"access_token": "access", "user_id": "42"}


def test_parallel_download_sessions_persist_one_renewal(tmp_path, monkeypatch):
    import time
    from concurrent.futures import ThreadPoolExecutor

    path = tmp_path / "session.json"
    path.write_text(
        json.dumps({"access_token": {"data": "expired"}, "refresh_token": {"data": "refresh"}})
    )
    renewals = []

    class Session:
        def load_session_from_file(self, file):
            saved = json.loads(file.read_text())
            self.access_token = saved["access_token"]["data"]
            if self.access_token == "expired":
                renewals.append("renewed")
                time.sleep(0.02)
                self.access_token = "current"
            self.refresh_token = "refresh"
            self.token_type = "Bearer"
            self.session_id = "session"
            self.is_pkce = False
            self.user = SimpleNamespace(id=42)
            return True

    monkeypatch.setattr("tidalapi.Session", Session)
    with ThreadPoolExecutor(max_workers=2) as pool:
        sessions = list(
            pool.map(lambda _: Tidal(TidalConfig(session_path=path)).download_session(), range(2))
        )
    assert renewals == ["renewed"]
    assert sessions == [{"access_token": "current", "user_id": "42"}] * 2
    assert json.loads(path.read_text())["access_token"]["data"] == "current"
    assert path.stat().st_mode & 0o777 == 0o600
