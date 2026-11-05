"""Shared admission, server retry guidance and bounded recovery without real sleeps."""

from datetime import UTC, datetime, timedelta
from email.utils import format_datetime

import httpx
import pytest

from crate_digger.integrations.openai_decisions.plugin import (
    OpenAIDecisions,
    OpenAIDecisionsConfig,
    _retry_delay,
)
from crate_digger.integrations.openai_decisions.rate_limits import RateGate, seconds, shared_gate
from crate_digger.judging.backend import JudgeError, JudgeUnavailable
from crate_digger.judging.questions import FIT


class Clock:
    def __init__(self):
        self.now = 100.0
        self.sleeps = []

    def __call__(self):
        return self.now

    def sleep(self, delay):
        self.sleeps.append(delay)
        self.now += delay


def backend(monkeypatch, respond, **config):
    monkeypatch.setenv("CRATE_DIGGER_OPENAI_API_KEY", "test-key")
    result = OpenAIDecisions(OpenAIDecisionsConfig(**config), httpx.MockTransport(respond))
    clock = Clock()
    result._rate = RateGate(0.25, clock=clock, sleep=clock.sleep)
    return result, clock


def test_shared_cooldown_paces_other_workers_and_respects_token_reset():
    clock = Clock()
    gate = RateGate(0.25, clock=clock, sleep=clock.sleep)
    gate.wait(20, 200)
    gate.throttle(8)
    gate.wait(20, 200)  # A different worker cannot bypass the first worker's cooldown.
    assert clock.now == 108
    gate.observe(
        httpx.Headers({"x-ratelimit-remaining-tokens": "10", "x-ratelimit-reset-tokens": "6m0s"})
    )
    with pytest.raises(JudgeUnavailable, match="deferred"):
        gate.wait(20, 200)
    gate.wait(20, 500)
    assert clock.now == 468
    assert shared_gate(("endpoint", "model", "key"), 0.25) is shared_gate(
        ("endpoint", "model", "key"), 0.25
    )
    assert shared_gate(("endpoint", "model", "other-key"), 0.25) is not shared_gate(
        ("endpoint", "model", "key"), 0.25
    )


@pytest.mark.parametrize("suffix", ["tokens", "project-tokens", "requests"])
def test_exhausted_header_budget_stops_every_worker_until_reset(suffix):
    clock = Clock()
    gate = RateGate(0, clock=clock, sleep=clock.sleep)
    gate.observe(
        httpx.Headers({f"x-ratelimit-remaining-{suffix}": "0", f"x-ratelimit-reset-{suffix}": "2s"})
    )
    gate.wait(1, 110)
    assert clock.now == 102


def test_retry_after_is_a_minimum_for_seconds_and_http_dates(monkeypatch):
    monkeypatch.setattr(
        "crate_digger.integrations.openai_decisions.plugin.random.uniform", lambda *a: 0.2
    )
    assert _retry_delay(httpx.Response(429, headers={"retry-after": "3"}), 0) == 3.2
    date = datetime.now(UTC) + timedelta(seconds=30)
    delay = _retry_delay(httpx.Response(429, headers={"retry-after": format_datetime(date)}), 0)
    assert 29 <= delay <= 30.3
    assert _retry_delay(httpx.Response(429, text="try again in 9s"), 0) == 9.2


def test_real_request_retries_with_shared_wait_events_and_server_error_details(monkeypatch):
    calls, events = [], []

    def respond(request):
        calls.append(request)
        if len(calls) == 1:
            return httpx.Response(
                429,
                headers={"retry-after": "7"},
                json={"error": {"code": "rate_limit_exceeded", "message": "token budget"}},
            )
        return httpx.Response(200, json={"answers": [{"name": "fit", "type": "score", "score": 4}]})

    client, clock = backend(monkeypatch, respond)
    client.progress = lambda event, payload: events.append((event, payload))
    assert client.ask("evidence", [FIT])[0] == {"fit": 1}
    assert len(calls) == 2 and clock.now >= 107
    assert events[0][0] == "assessment_waiting"
    assert events[0][1]["reason"] == "rate_limit_exceeded"


def test_retry_window_defers_without_ignoring_long_server_delay(monkeypatch):
    calls = []

    def respond(request):
        calls.append(request)
        return httpx.Response(
            429, headers={"retry-after": "120"}, json={"error": {"code": "rate_limit_exceeded"}}
        )

    client, clock = backend(monkeypatch, respond, retry_window_seconds=10)
    with pytest.raises(JudgeUnavailable, match="server retry delay"):
        client.ask("test", [FIT])
    assert len(calls) == 1 and clock.sleeps == []
    with pytest.raises(JudgeUnavailable, match="shared rate limit"):
        client.ask("other worker", [FIT])
    assert len(calls) == 1


def test_terminal_failure_preserves_code_and_request_id(monkeypatch):
    client, _ = backend(
        monkeypatch,
        lambda _: httpx.Response(
            429,
            headers={"x-request-id": "request-123"},
            json={"error": {"code": "rate_limit_exceeded", "message": "tokens per minute"}},
        ),
        max_retries=0,
    )
    with pytest.raises(JudgeError, match="rate_limit_exceeded.*tokens per minute.*request-123"):
        client.ask("evidence", [FIT])


def test_quota_stops_current_operation_but_a_new_operation_can_recover(monkeypatch):
    calls = []

    def respond(request):
        calls.append(request)
        return httpx.Response(
            429, json={"error": {"type": "insufficient_quota", "message": "fund account"}}
        )

    client, _ = backend(monkeypatch, respond)
    for _ in range(2):
        with pytest.raises(JudgeUnavailable, match="quota exhausted"):
            client.ask("evidence", [FIT])
    assert len(calls) == 1
    recovered, _ = backend(monkeypatch, lambda _: httpx.Response(200, json={"answers": []}))
    recovered._rate = client._rate
    recovered.ask("after funding", [FIT])


@pytest.mark.parametrize(
    "raw,expected",
    [("10ms", 0.01), ("1m2s", 62), ("2h", 7200), ("nan", None), ("bad", None), ("-1", None)],
)
def test_header_duration_parsing(raw, expected):
    assert seconds(raw) == expected
