"""SoundCloud covers use known recording IDs, preserve listening evidence and stay cached."""

from dataclasses import asdict

import httpx
import pytest
from conftest import add_set, track_id

from crate_digger.app.config import AppConfig
from crate_digger.app.services import Services
from crate_digger.integrations.soundcloud.plugin import SoundCloud, artwork_url
from crate_digger.providers.provider import Candidate

COVER = "https://i1.sndcdn.com/artworks-example-t500x500.jpg"
URL = "https://soundcloud.com/producer/song"


@pytest.fixture
def saved(tmp_path, monkeypatch):
    requests, status = [], {"code": 200, "thumbnail": COVER}

    def respond(request):
        requests.append(request)
        assert str(request.url).startswith("https://soundcloud.com/oembed?")
        assert request.url.params["url"] == "https://api.soundcloud.com/tracks/7"
        return httpx.Response(
            status["code"],
            json={
                "provider_name": "SoundCloud",
                "title": "Song by Producer",
                "thumbnail_url": status["thumbnail"],
                "html": "<script>never execute</script>",
            },
        )

    original = SoundCloud.__init__
    monkeypatch.setattr(
        SoundCloud,
        "__init__",
        lambda self, config: original(self, config, httpx.MockTransport(respond)),
    )
    svc = Services(
        AppConfig.model_validate(
            {
                "database": {"path": str(tmp_path / "db")},
                "providers": {"tidal": {"enabled": False}, "soundcloud": {"enabled": True}},
            }
        )
    )
    add_set(svc.db, "https://example.test/set", ["DJ"], ["Producer - Song"])
    tid = track_id(svc.db, "Producer - Song")
    evidence = {
        "method": "reference",
        "candidate": asdict(
            Candidate("7", URL, "Song", provenance={"source": "1001tracklists", "reference": "123"})
        ),
        "target": {"artist": "Producer", "title": "Song"},
    }
    with svc.db.connect() as conn:
        svc.db.links.set(conn, tid, "soundcloud", "7", URL, 99, evidence)
        svc.db.links.attempt(conn, tid, "soundcloud", "unavailable")
    return svc, tid, requests, status, evidence


def test_existing_source_link_without_media_references_gets_a_cached_cover(saved):
    svc, tid, requests, _, original = saved
    assert svc.artwork_show([tid])["pending"]["tracks"] == [tid]
    report = svc.artwork_enrich([tid])
    assert report["status"] == "done" and len(requests) == 1
    result = svc.artwork_show([tid])
    assert result["items"][0]["links"][0]["artwork_url"] == COVER
    assert result["pending"]["tracks"] == [] and len(requests) == 1
    with svc.db.connect() as conn:
        link = svc.db.links.for_provider(conn, "soundcloud")[tid]
        assert (link.external_id, link.url, link.score) == ("7", URL, 99)
        assert link.evidence["candidate"]["provenance"] == original["candidate"]["provenance"]
        assert link.evidence["method"] == "reference"
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM person_artwork WHERE provider='soundcloud'"
            ).fetchone()[0]
            == 0
        )
    svc.artwork_enrich([tid])
    assert len(requests) == 1


def test_cover_lookup_failures_preserve_the_playable_link_and_follow_error_cooldowns(saved):
    svc, tid, requests, status, evidence = saved
    status["code"] = 503
    report = svc.artwork_enrich([tid])
    assert report["status"] == "partial" and len(requests) == 1
    with svc.db.connect() as conn:
        link = svc.db.links.for_provider(conn, "soundcloud")[tid]
        assert (link.external_id, link.url, link.score, link.evidence) == ("7", URL, 99, evidence)
    svc.artwork_enrich([tid])
    assert len(requests) == 1


def test_a_missing_cover_never_invalidates_the_listening_link(saved):
    svc, tid, requests, status, _ = saved
    status["code"] = 404
    assert svc.artwork_enrich([tid])["status"] == "done"
    with svc.db.connect() as conn:
        link = svc.db.links.for_provider(conn, "soundcloud")[tid]
        assert link.external_id == "7" and link.url == URL
        assert link.evidence["artwork_checked"]
        assert link.evidence["candidate"]["artwork_url"] is None
    svc.artwork_enrich([tid])
    assert len(requests) == 1


def test_cover_requests_consume_the_shared_provider_budget(saved):
    svc, tid, requests, _, _ = saved
    svc.config.enrichment.lookup_budget = 0
    report = svc.artwork_enrich([tid])
    assert report["enrichment"]["deferred"] == 1 and not requests
    with svc.db.connect() as conn:
        assert svc.db.links.for_provider(conn, "soundcloud")[tid].external_id == "7"


@pytest.mark.parametrize(
    "value",
    [
        "http://i1.sndcdn.com/artworks-image.jpg",
        "https://i1.sndcdn.com.evil.test/artworks-image.jpg",
        "https://user@i1.sndcdn.com/artworks-image.jpg",
        "https://i1.sndcdn.com:8443/artworks-image.jpg",
        "https://i1.sndcdn.com/avatars-image.jpg",
        "https://i1.sndcdn.com/default_avatar.jpg",
        "https://evil.test/artworks-image.jpg",
        None,
    ],
)
def test_soundcloud_cover_hosts_and_non_artwork_placeholders_are_rejected(value):
    assert artwork_url(value) is None


def test_valid_soundcloud_cover_hosts_are_retained():
    assert artwork_url(COVER) == COVER
    assert artwork_url(COVER.replace("i1.", "i2.")) == COVER.replace("i1.", "i2.")
