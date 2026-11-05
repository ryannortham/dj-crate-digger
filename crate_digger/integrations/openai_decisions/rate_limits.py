"""One admission gate for all workers sharing an API key, endpoint and model."""

import math
import re
import threading
import time

from crate_digger.judging.backend import JudgeUnavailable


def seconds(value):
    if value is None:
        return None
    try:
        result = float(value)
    except ValueError:
        parts = re.findall(r"([\d.]+)(ms|s|m|h)", value)
        if not parts or "".join(a + b for a, b in parts) != value:
            return None
        try:
            result = sum(float(a) * {"ms": 0.001, "s": 1, "m": 60, "h": 3600}[b] for a, b in parts)
        except ValueError:
            return None
    return result if math.isfinite(result) and result >= 0 else None


class RateGate:
    def __init__(self, spacing, *, clock=None, sleep=None):
        self.clock = clock or time.monotonic
        self.sleep = sleep or time.sleep
        self.lock = threading.Lock()
        self.spacing = spacing
        self.minimum_spacing = spacing
        self.next_start = self.paused_until = 0.0
        self.remaining = None
        self.reset_at = 0.0

    def wait(self, tokens, deadline):
        while True:
            with self.lock:
                now = self.clock()
                if now >= self.reset_at:
                    self.remaining = None
                ready = max(self.next_start, self.paused_until)
                if self.remaining is not None and tokens > self.remaining and now < self.reset_at:
                    ready = max(ready, self.reset_at)
                if now >= deadline or ready > deadline:
                    raise JudgeUnavailable(
                        "Assessment requests deferred until the shared rate limit resets."
                    )
                delay = ready - now
                if delay <= 0:
                    self.next_start = now + self.spacing
                    if self.remaining is not None:
                        self.remaining = max(0, self.remaining - tokens)
                    return
            self.sleep(delay)

    def throttle(self, delay):
        with self.lock:
            self.paused_until = max(self.paused_until, self.clock() + delay)
            self.spacing = min(5.0, max(0.5, self.spacing * 2))

    def observe(self, headers):
        with self.lock:
            now = self.clock()
            for suffix in ("tokens", "project-tokens", "requests"):
                try:
                    remaining = float(headers.get(f"x-ratelimit-remaining-{suffix}", ""))
                except ValueError:
                    continue
                reset = seconds(headers.get(f"x-ratelimit-reset-{suffix}"))
                if not math.isfinite(remaining) or remaining < 0 or reset is None:
                    continue
                if suffix == "tokens":
                    self.remaining = (
                        remaining if self.remaining is None else min(self.remaining, remaining)
                    )
                    self.reset_at = now + reset
                if remaining == 0:
                    self.paused_until = max(self.paused_until, now + reset)

    def success(self):
        with self.lock:
            self.spacing = max(self.minimum_spacing, self.spacing * 0.9)


_GATES = {}
_LOCK = threading.Lock()


def shared_gate(key, spacing):
    with _LOCK:
        gate = _GATES.setdefault(key, RateGate(spacing))
        with gate.lock:
            gate.minimum_spacing = spacing
            gate.spacing = max(gate.spacing, spacing)
        return gate
