"""Public search delegates name extraction to Responses; IO stays bounded."""

import json

import httpx
import pytest
from conftest import add_set, track_id

from crate_digger.integrations.soundcloud.matching import upload_candidate
from crate_digger.integrations.soundcloud.parsing import ParsingConfig
from crate_digger.integrations.soundcloud.plugin import SoundCloud, SoundCloudConfig
from crate_digger.models.tracklist import TrackRef
from crate_digger.plugins import SecretRef
from crate_digger.providers import links
from crate_digger.providers.provider import LookupBudget, LookupDeferred


def upload(**kwargs):
    return {
        "id": 7,
        "title": "Artist: Song [UNRELEASED]",
        "permalink_url": "https://soundcloud.com/label/song",
        "duration": 240000,
        "user": {"username": "Label"},
        **kwargs,
    }


def parsed(title="Song", artists=None, versions=None, single=True):
    return {
        "base_title": title,
        "artist_candidates": artists or ["Artist", "Label"],
        "versions": versions or [],
        "is_single_track": single,
    }


def response(value):
    return httpx.Response(
        200,
        json={
            "status": "completed",
            "output": [
                {"type": "message", "content": [{"type": "output_text", "text": json.dumps(value)}]}
            ],
        },
    )


def provider(items, result=None, requests=None, parse_status=200):
    def respond(request):
        if requests is not None:
            requests.append(request)
        if request.url.host == "api.openai.com":
            if parse_status != 200:
                return httpx.Response(parse_status)
            return response(result or parsed())
        if request.url.path == "/":
            return httpx.Response(200, text='<script src="https://a-v2.sndcdn.com/app.js">')
        if request.url.host == "a-v2.sndcdn.com":
            return httpx.Response(200, text='client_id:"' + "a" * 32 + '"')
        if "get_medialink" in request.url.path:
            return httpx.Response(503)
        assert request.url.path == "/search/tracks"
        assert "Authorization" not in request.headers
        return httpx.Response(200, json={"collection": items})

    config = SoundCloudConfig(
        enabled=True, parsing=ParsingConfig(api_key=SecretRef(env="TEST_PARSE_KEY", files=[]))
    )
    return SoundCloud(config, httpx.MockTransport(respond))


@pytest.fixture(autouse=True)
def key(monkeypatch):
    monkeypatch.setenv("TEST_PARSE_KEY", "test-key")


def test_search_uses_target_independent_parsed_fields_and_reuses_cache():
    requests = []
    p = provider([upload()], requests=requests)
    found = p.resolve(TrackRef("Artist", "Song"), [])
    assert found.external_id == "7" and found.title == "Song"
    assert found.provenance["parser_model"] == "gpt-6-luna"
    call = next(r for r in requests if r.url.host == "api.openai.com")
    body = json.loads(call.content)
    assert body["text"]["format"]["strict"] is True
    assert "target" not in json.loads(body["input"][0]["content"][0]["text"])
    assert p.resolve(TrackRef("Artist", "Song"), []).external_id == "7"
    assert sum(r.url.host == "api.openai.com" for r in requests) == 1


@pytest.mark.parametrize("limit", [0, 1, 2, 3, 4])
def test_discovery_search_and_parsing_each_consume_budget(limit):
    requests = []
    p = provider([upload()], requests=requests)
    allowance = LookupBudget(limit)
    if limit < 4:
        with pytest.raises(LookupDeferred):
            p.resolve(TrackRef("Artist", "Song"), [], allowance)
    else:
        assert p.resolve(TrackRef("Artist", "Song"), [], allowance)
    assert len(requests) == allowance.used == limit


@pytest.mark.parametrize(
    "metadata",
    [
        {"duration": 3600000},
        {"duration": True},
        {"id": "bad"},
        {"permalink_url": "https://soundcloud.com.evil.test/a/b"},
        {"permalink_url": "https://soundcloud.com:443/a/b"},
    ],
)
def test_invalid_upload_is_rejected_without_parsing(metadata):
    class NoParser:
        def parse(self, *args):
            raise AssertionError("Should not parse invalid upload")

    assert upload_candidate(upload(**metadata), NoParser()) is None


@pytest.mark.parametrize(
    "result",
    [
        parsed(single=False),
        parsed(title=None),
        parsed(artists=["Other Artist"]),
        parsed(versions=[{"creators": ["Other"], "label": "Remix"}]),
    ],
)
def test_unusable_or_wrong_recording_does_not_match(result):
    assert provider([upload()], result).resolve(TrackRef("Artist", "Song"), []) is None


def test_named_remix_edit_uses_structured_creators_without_regex_cleanup():
    result = parsed(versions=[{"creators": ["One", "Two"], "label": "Remix"}])
    found = provider([upload()], result).resolve(TrackRef("Artist", "Song (One & Two Edit)"), [])
    assert found and found.title == "Song (One & Two Remix)"


def test_error_preserves_existing_link_and_reports_failure(db):
    add_set(db, "set", ["DJ"], ["Artist - Song"])
    tid = track_id(db, "Artist - Song")
    assert links.match(db, provider([upload()]), [tid])["matched"] == 1
    failed = provider([upload()], parse_status=503)
    failed.uploads.parser.config.model = "changed-model"
    report = links.match(db, failed, [tid], force=True)
    assert report["failed"] == 1 and report["invalidated"] == 0
    with db.read() as conn:
        assert db.links.for_provider(conn, "soundcloud")[tid].external_id == "7"


def test_reference_error_can_recover_through_public_search():
    assert (
        provider([upload()])
        .resolve(TrackRef("Artist", "Song"), [{"source": "1001tracklists", "reference": "123"}])
        .external_id
        == "7"
    )


def test_rotated_client_id_is_rediscovered_once():
    requests = []
    p = provider([upload()], requests=requests)
    original = p.uploads.transport

    def respond(request):
        if request.url.params.get("client_id") == "expired":
            requests.append(request)
            return httpx.Response(401)
        return original.handle_request(request)

    p.uploads.transport = httpx.MockTransport(respond)
    p.uploads.client_id = "expired"
    assert p.resolve(TrackRef("Artist", "Song"), [], LookupBudget(5))
    assert len(requests) == 5


def test_untrusted_discovery_script_is_not_followed():
    requests = []
    p = provider([], requests=requests)

    def respond(request):
        requests.append(request)
        return httpx.Response(200, text='<script src="https://evil.test/app.js">')

    p.uploads.transport = httpx.MockTransport(respond)
    with pytest.raises(ValueError, match="public search is unavailable"):
        p.resolve(TrackRef("Artist", "Song"), [], LookupBudget(10))
    assert len(requests) == 1
