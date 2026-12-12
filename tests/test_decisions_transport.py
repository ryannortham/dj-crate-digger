"""Connection ownership across concurrent judge requests."""

import httpx
import pytest

from crate_digger.integrations.openai_decisions.plugin import OpenAIDecisions, OpenAIDecisionsConfig
from crate_digger.judging.judge import Judge
from crate_digger.judging.questions import FIT


def test_pool_is_reused_and_closed_after_workers(db, monkeypatch):
    monkeypatch.setenv("CRATE_DIGGER_OPENAI_API_KEY", "test-key")
    clients = []
    original = httpx.Client

    def client_factory(**kwargs):
        client = original(**kwargs)
        clients.append(client)
        return client

    monkeypatch.setattr(httpx, "Client", client_factory)
    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            200,
            json={
                "answers": [{"name": "fit", "type": "score", "score": 3}],
                "usage": {"input_tokens": 10},
            },
        )
    )
    backend = OpenAIDecisions(OpenAIDecisionsConfig(request_spacing_seconds=0), transport)
    judge = Judge(db, backend, persist=False, workers=4)
    assert judge.ask_many([(None, str(i), [FIT]) for i in range(20)]) == [{"fit": 0.75}] * 20
    assert len(clients) == 1
    assert clients[0].is_closed
    assert judge.ask(None, "standalone", [FIT]) == {"fit": 0.75}
    assert len(clients) == 2
    assert clients[1].is_closed


def test_nested_sessions_close_on_exception():
    backend = OpenAIDecisions(OpenAIDecisionsConfig())
    with pytest.raises(RuntimeError), backend.session() as outer:
        with backend.session() as inner:
            assert inner is outer
        assert not outer.is_closed
        raise RuntimeError("interrupted")
    assert outer.is_closed


def test_shared_prefix_cache_boundary_and_usage(monkeypatch):
    monkeypatch.setenv("CRATE_DIGGER_OPENAI_API_KEY", "test-key")
    seen = []

    def respond(request):
        import json

        seen.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "answers": [],
                "usage": {
                    "input_tokens": 1200,
                    "input_tokens_details": {"cached_tokens": 1000, "cache_write_tokens": 0},
                },
            },
        )

    backend = OpenAIDecisions(OpenAIDecisionsConfig(), httpx.MockTransport(respond))
    backend.ask("stable context\n\nCandidate evidence:\ntrack", [FIT])
    assert seen[0]["input"][0]["content"][0]["prompt_cache_breakpoint"] == {"mode": "explicit"}
    assert seen[0]["input"][0]["content"][1]["text"].endswith("track")
    assert backend.usage_totals["cached_tokens"] == 1000


def test_exhausted_credits_stop_without_retry(monkeypatch):
    from crate_digger.judging.backend import JudgeUnavailable

    monkeypatch.setenv("CRATE_DIGGER_OPENAI_API_KEY", "test-key")
    calls = []

    def respond(request):
        calls.append(request)
        return httpx.Response(
            429, json={"error": {"code": "credit_balance_exhausted", "message": "empty"}}
        )

    backend = OpenAIDecisions(OpenAIDecisionsConfig(), httpx.MockTransport(respond))
    with pytest.raises(JudgeUnavailable, match="quota exhausted"):
        backend.ask("test", [FIT])
    assert len(calls) == 1
