"""Public upload matching, source recovery and persistence without live services."""

import httpx
import pytest
from conftest import add_set, track_id

from crate_digger.integrations.soundcloud.matching import upload_candidate, upload_title
from crate_digger.integrations.soundcloud.plugin import SoundCloud, SoundCloudConfig
from crate_digger.models.tracklist import TrackRef
from crate_digger.providers import links
from crate_digger.providers.matching import best_match
from crate_digger.providers.provider import LookupBudget, LookupDeferred


def upload(title="That's Just Jazz! [OUT MAY 15]", **kwargs):
    return {
        "id": 7,
        "title": title,
        "permalink_url": "https://soundcloud.com/maccabihouse/thats-just-jazz",
        "duration": 291336,
        "user": {"username": "Maccabi House"},
        "description": "https://soundcloud.com/enamourmusic\nEnamour opens the release.",
        **kwargs,
    }


def provider(items, requests=None, status=200):
    def respond(request):
        if requests is not None:
            requests.append(request)
        if request.url.path == "/":
            return httpx.Response(200, text='<script src="https://a-v2.sndcdn.com/assets/app.js">')
        if request.url.host == "a-v2.sndcdn.com":
            return httpx.Response(200, text='client_id:"' + "a" * 32 + '"')
        if "get_medialink" in request.url.path:
            return httpx.Response(503)
        assert request.url.path == "/search/tracks"
        assert "Authorization" not in request.headers
        return httpx.Response(status, json={"collection": items})

    return SoundCloud(SoundCloudConfig(enabled=True), httpx.MockTransport(respond))


def test_label_upload_with_linked_artist_matches_without_using_label_as_artist():
    target = TrackRef("Enamour", "That's Just Jazz!")
    found = provider([upload()]).resolve(target, [])
    assert found.external_id == "7" and found.title == target.title
    assert "Enamour" in found.artists
    assert found.provenance["upload_title"] == "That's Just Jazz! [OUT MAY 15]"
    assert found.provenance["method"] == "search"


@pytest.mark.parametrize(
    "metadata",
    [
        {"title": "Premiere: Artist - Song (One Extended Remix) [FREE DOWNLOAD]"},
        {"title": "Song (One Remix)", "publisher_metadata": {"artist": "Artist"}},
        {"title": "Song (One Remix)", "user": {"username": "Artist"}},
    ],
)
def test_independent_artist_credits_and_promotion_preserve_named_versions(metadata):
    target = TrackRef("Artist", "Song (One Remix)")
    found = provider([upload(**metadata)]).resolve(target, [])
    assert found and best_match([found], target.artist, target.title)[1] == 100


@pytest.mark.parametrize(
    "metadata",
    [
        {"title": "That's Just Jazz! (Other Remix)"},
        {"title": "That's Just Jazz! (VIP)"},
        {"title": "That's Just Jazz!", "description": "Supported by Enamour"},
        {"title": "That's Just Jazz!", "description": "", "user": {"username": "Enamour Fan"}},
        {"title": "That's Just Jazz!", "duration": 3600000},
        {"title": "DJ Mix - That's Just Jazz!"},
        {"title": "That's Just Jazz!", "permalink_url": "https://soundcloud.com.evil.test/a/b"},
    ],
)
def test_wrong_versions_mentions_and_sets_do_not_match(metadata):
    assert (
        provider([upload(**metadata)]).resolve(TrackRef("Enamour", "That's Just Jazz!"), []) is None
    )


def test_original_artist_required_even_when_remixer_uploaded_it():
    target = TrackRef("Chris Lake", "Lose My Mind (Walker & Royce Remix)")
    item = upload(
        "Lose My Mind (Walker & Royce Remix)",
        user={"username": "Walker & Royce"},
        description="",
    )
    assert provider([item]).resolve(target, []) is None


def test_joint_remixer_and_spelling_matches_without_changing_song_title():
    target = TrackRef("Chris Lake", "Lose My Mind (Walker & Royce Remix)")
    item = upload("Chris Lake - Lose My Mind (Walker and Royce Remix)", description="")
    assert provider([item]).resolve(target, [])
    assert upload_title("You and Me (Other Remix)") == "You and Me (Other Remix)"


def test_wrong_reference_version_continues_to_next_reference_candidate():
    calls = []

    def respond(request):
        calls.append(request)
        if "get_medialink" in request.url.path:
            return httpx.Response(
                200,
                json={
                    "success": True,
                    "data": [
                        {"source": "10", "playerId": str(i), "isDeleted": False} for i in (1, 2)
                    ],
                },
            )
        title = (
            "Song (Wrong Remix)" if request.url.params["url"].endswith("/1") else "Song (One Remix)"
        )
        return httpx.Response(
            200, json={"provider_name": "SoundCloud", "title": title + " by Label"}
        )

    p = SoundCloud(SoundCloudConfig(), httpx.MockTransport(respond))
    found = p.resolve(
        TrackRef("Artist", "Song (One Remix)"),
        [
            {
                "source": "1001tracklists",
                "reference": "123",
                "source_url": "https://test/set",
                "tracklist_id": 1,
            }
        ],
    )
    assert found.external_id == "2" and len(calls) == 3


def test_reference_failure_can_recover_through_search_but_miss_preserves_error():
    references = [{"source": "1001tracklists", "reference": "123"}]
    target = TrackRef("Enamour", "That's Just Jazz!")
    assert provider([upload()]).resolve(target, references).external_id == "7"
    with pytest.raises(RuntimeError, match="resolution failed"):
        provider([]).resolve(target, references)


@pytest.mark.parametrize("limit", [0, 1, 2, 3])
def test_discovery_and_search_each_consume_budget(limit):
    requests = []
    p = provider([upload()], requests)
    budget = LookupBudget(limit)
    if limit < 3:
        with pytest.raises(LookupDeferred):
            p.resolve(TrackRef("Enamour", "That's Just Jazz!"), [], budget)
    else:
        assert p.resolve(TrackRef("Enamour", "That's Just Jazz!"), [], budget)
    assert len(requests) == budget.used == limit


def test_old_unavailable_attempt_is_retried_then_saved_and_reused(db):
    add_set(db, "set", ["Odd Mob"], ["Enamour - That's Just Jazz!"])
    tid = track_id(db, "Enamour - That's Just Jazz!")
    with db.connect() as conn:
        db.links.attempt(conn, tid, "soundcloud", "unavailable")
    requests = []
    p = provider([upload()], requests)
    assert links.match(db, p, [tid])["matched"] == 1
    with db.connect() as conn:
        saved = db.links.for_provider(conn, "soundcloud")[tid]
        assert saved.evidence["method"] == "search" and saved.score == 100
    assert links.match(db, p, [tid])["skipped"] == 1 and len(requests) == 3
    p = provider([], status=503)
    report = links.match(db, p, [tid], force=True)
    assert report["failed"] == 1 and report["invalidated"] == 0
    with db.connect() as conn:
        assert db.links.for_provider(conn, "soundcloud")[tid].external_id == "7"


def test_title_cleaning_does_not_remove_unknown_or_version_labels():
    assert upload_title("Song (VIP) [Different Song]") == "Song (VIP) [Different Song]"
    assert upload_candidate(upload(description=""), TrackRef("Enamour", "That's Just Jazz!"))


def test_rotated_public_client_id_is_rediscovered_once_within_budget():
    requests = []
    p = provider([upload()], requests)
    transport = p.transport

    def respond(request):
        if request.url.params.get("client_id") == "expired":
            requests.append(request)
            return httpx.Response(401)
        return transport.handle_request(request)

    p.uploads.transport = httpx.MockTransport(respond)
    p.uploads.client_id = "expired"
    budget = LookupBudget(4)
    assert p.resolve(TrackRef("Enamour", "That's Just Jazz!"), [], budget)
    assert len(requests) == budget.used == 4


def test_public_discovery_never_follows_untrusted_script_locations():
    requests = []

    def respond(request):
        requests.append(request)
        return httpx.Response(200, text='<script src="https://evil.test/script.js">')

    p = SoundCloud(SoundCloudConfig(), httpx.MockTransport(respond))
    with pytest.raises(ValueError, match="public search is unavailable"):
        p.resolve(TrackRef("Artist", "Song"), [], LookupBudget(10))
    assert len(requests) == 1
