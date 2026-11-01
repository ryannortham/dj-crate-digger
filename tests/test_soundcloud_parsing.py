import json

import httpx
import pytest

from crate_digger.integrations.soundcloud import parsing
from crate_digger.integrations.soundcloud.parsing import ParsingConfig, UploadParser
from crate_digger.providers.provider import LookupBudget, LookupDeferred

METADATA = {"title": "Song - Artist ID.wav", "uploader": "Label", "duration_ms": 240000}
PARSED = {
    "base_title": "Song",
    "artist_candidates": ["Artist", "Label"],
    "versions": [{"creators": ["One", "Two"], "label": "Remix"}],
    "is_single_track": True,
}


def reply(text=None, status="completed"):
    return httpx.Response(
        200,
        json={
            "status": status,
            "output": [
                {
                    "type": "message",
                    "content": [{"type": "output_text", "text": text or json.dumps(PARSED)}],
                }
            ],
        },
    )


@pytest.fixture
def config(tmp_path, monkeypatch):
    monkeypatch.setenv("CRATE_DIGGER_OPENAI_API_KEY", "test")
    return ParsingConfig(cache_dir=tmp_path / "parses")


def test_wire_contract_target_independent_durable_cache_and_rendering(config, monkeypatch):
    requests = []

    def respond(request):
        requests.append(request)
        assert request.headers["authorization"] == "Bearer test"
        assert str(request.url) == "https://api.openai.com/v1/responses"
        body = json.loads(request.content)
        assert body["model"] == "gpt-6-luna" and body["reasoning"] == {"effort": "none"}
        assert body["store"] is False
        assert json.loads(body["input"][0]["content"][0]["text"]) == METADATA
        assert body["text"]["format"]["strict"] is True
        assert body["text"]["format"]["schema"]["additionalProperties"] is False
        return reply()

    p = UploadParser(config, httpx.MockTransport(respond))
    budget = LookupBudget(1)
    assert p.parse(METADATA, budget).title() == "Song (One & Two Remix)"
    assert budget.used == 1
    # A new process/parser can reuse the cache without a key or lookup allowance.
    monkeypatch.delenv("CRATE_DIGGER_OPENAI_API_KEY")
    assert UploadParser(config).parse(METADATA, LookupBudget(0)).base_title == "Song"
    assert len(requests) == 1


@pytest.mark.parametrize("change", ["metadata", "model", "instructions", "corrupt"])
def test_cache_invalidates_exact_material(config, monkeypatch, change):
    calls = []
    p = UploadParser(config, httpx.MockTransport(lambda r: (calls.append(r), reply())[1]))
    p.parse(METADATA)
    value = dict(METADATA)
    if change == "metadata":
        value["title"] = "Different"
    elif change == "model":
        config.model = "different-model"
    elif change == "instructions":
        monkeypatch.setattr(parsing, "INSTRUCTIONS", parsing.INSTRUCTIONS + " Changed.")
    else:
        next(config.cache_dir.glob("*.json")).write_text("invalid")
    p.parse(value)
    assert len(calls) == 2


def test_malformed_output_retries_once_and_only_caches_valid_output(config):
    calls = []

    def respond(request):
        calls.append(request)
        return reply("not JSON") if len(calls) == 1 else reply()

    budget = LookupBudget(2)
    assert UploadParser(config, httpx.MockTransport(respond)).parse(METADATA, budget)
    assert len(calls) == budget.used == 2
    assert len(list(config.cache_dir.glob("*.json"))) == 1


@pytest.mark.parametrize("kind", ["malformed", "incomplete", "refused", "missing", "wrong_type"])
def test_invalid_outputs_never_become_misses_or_cached_defaults(config, kind):
    calls = []

    def respond(request):
        calls.append(request)
        if kind == "malformed":
            return reply("not JSON")
        if kind == "incomplete":
            return reply(status="incomplete")
        if kind == "refused":
            return httpx.Response(
                200,
                json={
                    "status": "completed",
                    "output": [{"content": [{"type": "refusal", "refusal": "no"}]}],
                },
            )
        if kind == "wrong_type":
            return reply(json.dumps(PARSED | {"is_single_track": "true"}))
        return reply("{}")

    with pytest.raises(RuntimeError, match="Invalid SoundCloud"):
        UploadParser(config, httpx.MockTransport(respond)).parse(METADATA)
    assert len(calls) == 2 and not list(config.cache_dir.glob("*.json"))


@pytest.mark.parametrize("status", [401, 403, 429])
def test_unavailable_key_or_quota_stops_further_requests(config, status):
    calls = []

    def respond(request):
        calls.append(request)
        return httpx.Response(status)

    p = UploadParser(config, httpx.MockTransport(respond))
    for _ in range(2):
        with pytest.raises(RuntimeError, match="unavailable"):
            p.parse(METADATA)
    assert len(calls) == 1


def test_retry_obeys_budget_and_failed_parse_is_not_cached(config):
    calls = []
    p = UploadParser(config, httpx.MockTransport(lambda r: (calls.append(r), reply("bad"))[1]))
    with pytest.raises(LookupDeferred):
        p.parse(METADATA, LookupBudget(1))
    assert len(calls) == 1 and not list(config.cache_dir.glob("*.json"))


def test_missing_key_never_calls_api(config, monkeypatch):
    monkeypatch.delenv("CRATE_DIGGER_OPENAI_API_KEY")
    with pytest.raises(RuntimeError, match="requires an OpenAI"):
        UploadParser(config).parse(METADATA)
