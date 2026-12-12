"""The OpenAI Decisions API as the judge backend."""

from __future__ import annotations

import hashlib
import json
import math
import random
import re
import threading
from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from itertools import batched
from typing import Any

import httpx
from pydantic import Field

from crate_digger.integrations.openai_decisions.rate_limits import RateGate, shared_gate
from crate_digger.judging.backend import JudgeBackend, JudgeError, JudgeUnavailable
from crate_digger.judging.inputs import AssessmentInput, BilledTokens
from crate_digger.judging.questions import ChoiceAnswer, ChoiceQuestion, Question
from crate_digger.plugins import ConfigModel, SecretRef, secret


class OpenAIDecisionsConfig(ConfigModel):
    base_url: str = "https://api.openai.com/v1"
    model: str = "gpt-6-luna"
    # Not OPENAI_API_KEY: shells often point that at a gateway key OpenAI rejects, and an
    # environment variable wins over the key file.
    api_key: SecretRef = Field(
        default_factory=lambda: secret("CRATE_DIGGER_OPENAI_API_KEY", "openai_api_key")
    )
    timeout_seconds: float = 60.0
    max_concurrency: int = Field(default=4, ge=1, le=64)
    max_retries: int = Field(default=4, ge=0, le=10)
    request_spacing_seconds: float = Field(default=0.25, ge=0, le=60)
    retry_window_seconds: float = Field(default=120, ge=1, le=600)
    usd_per_million_input_tokens: float = 0.10
    usd_per_million_cached_tokens: float = 0.01
    usd_per_million_cache_write_30m_tokens: float = 0.125
    usd_per_million_cache_write_12h_tokens: float = 0.25
    long_context_threshold: int = 272_000
    long_context_multiplier: float = 2.0


def question_payload(question: Question | ChoiceQuestion) -> dict[str, Any]:
    body: dict[str, Any] = {
        "type": "choice" if isinstance(question, ChoiceQuestion) else question.type,
        "name": question.name,
        "instructions": question.instructions,
    }
    if isinstance(question, ChoiceQuestion):
        body["choices"] = [
            {"value": value, "description": text} for value, text in question.choices
        ]
    elif question.type == "score":
        body["levels"] = [{"label": label, "description": text} for label, text in question.levels]
    return body


def value(question: Question, answer: dict[str, Any]) -> float | None:
    """Return a 0-1 value, or None for a refusal or unexpected answer."""
    if answer.get("type") == "predicate" and question.type == "predicate":
        probability = answer.get("probability")
        if probability is None or isinstance(probability, bool):
            return None
        try:
            probability = float(probability)
        except (TypeError, ValueError):
            return None
        return probability if math.isfinite(probability) and 0 <= probability <= 1 else None
    if answer.get("type") == "score" and question.type == "score":
        score = answer.get("score")
        if score is None or isinstance(score, bool):
            return None
        try:
            score = float(score)
        except (TypeError, ValueError):
            return None
        maximum = len(question.levels) - 1
        return (
            score / maximum
            if maximum > 0 and math.isfinite(score) and 0 <= score <= maximum
            else None
        )
    return None


RETRY_STATUSES = {429, 500, 502, 503, 504}


def _retry_delay(response: httpx.Response, attempt: int) -> float:
    try:
        delay = float(response.headers.get("retry-after", ""))
        if not math.isfinite(delay) or delay < 0:
            raise ValueError("Invalid retry delay")
        return delay + random.uniform(0, 0.25)  # noqa: S311 - Retry jitter, never credentials or security decisions.
    except ValueError:
        try:
            date = parsedate_to_datetime(response.headers.get("retry-after", ""))
            if date.tzinfo is None:
                date = date.replace(tzinfo=UTC)
            return max(0, (date - datetime.now(UTC)).total_seconds()) + random.uniform(0, 0.25)  # noqa: S311 - Retry jitter, never credentials or security decisions.
        except (TypeError, ValueError, OverflowError):
            pass
        match = re.search(r"try again in ([\d.]+)s", response.text)
        return (float(match.group(1)) if match else min(2.0**attempt, 30.0)) + random.uniform(  # noqa: S311 - Retry jitter, never credentials or security decisions.
            0, 0.25
        )


class OpenAIDecisions(JudgeBackend):
    name = "openai_decisions"
    label = "OpenAI Decisions"
    setup_description = "Assess discovered tracks against your listening taste."
    check_description = "Sends one small, billable test request using your API key and model."
    setup_fields = {
        "api_key": (
            "API key",
            "Stored privately on the server. Your saved key is never displayed.",
        ),
        "model": (
            "Assessment model",
            "Changing the model requires new track assessments on your next dig.",
        ),
        "base_url": ("API address", "The API endpoint used for music assessment."),
        "max_concurrency": (
            "Concurrent assessments",
            "Maximum number of requests at once, from 1 to 64.",
        ),
    }
    capabilities = ("predicate", "score", "choice")
    config_model = OpenAIDecisionsConfig
    moved_keys = {"decisions": "judge.openai_decisions"}
    config: OpenAIDecisionsConfig

    def __init__(self, config: OpenAIDecisionsConfig, transport: httpx.BaseTransport | None = None):
        super().__init__(config)
        self.transport = transport
        self.max_concurrency = config.max_concurrency
        self._client: httpx.Client | None = None
        self._session_lock = threading.Lock()
        self._sessions = 0
        key = hashlib.sha256(config.api_key.read().encode()).hexdigest()
        self._rate = (
            shared_gate((config.base_url, config.model, key), config.request_spacing_seconds)
            if transport is None
            else RateGate(config.request_spacing_seconds)
        )
        self.progress = None
        self._unavailable = None
        self.usage_totals = {"cached_tokens": 0, "cache_write_tokens": 0}

    @contextmanager
    def session(self) -> Generator[httpx.Client, None, None]:
        """Share a connection pool across workers; close after the last session exits."""
        with self._session_lock:
            if self._client is None:
                self._client = httpx.Client(
                    base_url=self.config.base_url,
                    timeout=self.config.timeout_seconds,
                    transport=self.transport,
                    limits=httpx.Limits(
                        max_connections=self.max_concurrency,
                        max_keepalive_connections=self.max_concurrency,
                    ),
                )
            client = self._client
            self._sessions += 1
        try:
            yield client
        finally:
            with self._session_lock:
                self._sessions -= 1
                if self._sessions == 0:
                    self._client = None
                    client.close()

    @property
    def model(self) -> str:
        return self.config.model

    def available(self) -> bool:
        return bool(self.config.api_key.read())

    def health(self) -> list[str]:
        if self.available():
            return []
        return [
            f"Set {self.config.api_key.sources()} so fit can rank tracks; "
            "tracks without current taste assessments are withheld from recommendations."
        ]

    def check(self) -> str:
        probe = type(self)(
            self.config.model_copy(update={"timeout_seconds": 15.0, "max_retries": 0}),
            transport=self.transport,
        )
        answers, _ = probe.ask(
            "Connection test.",
            [Question("connection", "Does the input contain the words Connection test?")],
        )
        if answers.get("connection") is None:
            raise JudgeError("The assessment service did not return a valid test answer.")
        return f"API key accepted. {self.config.model} returned a valid test assessment."

    def cache_material(self, question: Question | ChoiceQuestion, text: AssessmentInput) -> str:
        return json.dumps([self.config.model, question_payload(question), text], sort_keys=True)

    def input_hashes(self, questions: list[Question], text: AssessmentInput) -> list[str]:
        # json.dumps([model, question, text], sort_keys=True) has one shared suffix.
        # Encode that potentially large input once without changing existing cache keys.
        suffix = (", " + json.dumps(text, sort_keys=True) + "]").encode()

        def digests(group):
            result = []
            for question in group:
                prefix = json.dumps([self.config.model, question_payload(question)], sort_keys=True)
                digest = hashlib.sha256(prefix[:-1].encode())
                digest.update(suffix)
                result.append(digest.hexdigest())
            return result

        workers = min(4, self.config.max_concurrency, len(questions))
        if workers < 2 or len(suffix) * len(questions) < 8 * 1024 * 1024:
            return digests(questions)
        # hashlib releases the GIL on large updates. Each worker reuses the same
        # immutable suffix, and map preserves the question order for cache lookup.
        groups = batched(questions, math.ceil(len(questions) / workers))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            return [value for group in pool.map(digests, groups) for value in group]

    def cost(self, input_tokens: int) -> float:
        return input_tokens * self.config.usd_per_million_input_tokens / 1_000_000

    def _request(self, text: AssessmentInput, questions: list[dict]) -> tuple[dict, int]:
        key = self.config.api_key.read()
        if not key:
            raise JudgeUnavailable(f"No Decisions API key: set {self.config.api_key.sources()}")
        payload = {
            "model": self.config.model,
            "input": text,
            "questions": questions,
        }
        marker = "\n\nCandidate evidence:\n"
        if isinstance(text, str) and marker in text:
            shared, candidates = text.split(marker, 1)
            payload["input"] = [
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "input_text",
                            "text": shared,
                            "prompt_cache_breakpoint": {"mode": "explicit"},
                        },
                        {"type": "input_text", "text": marker + candidates},
                    ],
                }
            ]
            payload["prompt_cache_options"] = {"mode": "explicit", "ttl": "30m"}
        try:
            with self.session() as client:
                deadline = self._rate.clock() + self.config.retry_window_seconds
                estimated_tokens = max(1, len(json.dumps(payload).encode()) // 3)
                for attempt in range(self.config.max_retries + 1):
                    if self._unavailable:
                        raise JudgeUnavailable(self._unavailable)
                    self._rate.wait(estimated_tokens, deadline)
                    if self._unavailable:
                        raise JudgeUnavailable(self._unavailable)
                    response = client.post(
                        "/decisions",
                        headers={"Authorization": f"Bearer {key}"},
                        json=payload,
                        timeout=min(
                            self.config.timeout_seconds, max(0.01, deadline - self._rate.clock())
                        ),
                    )
                    self._rate.observe(response.headers)
                    error = self._request_error(response)
                    if response.status_code in RETRY_STATUSES:
                        delay = _retry_delay(response, attempt)
                        self._rate.throttle(delay)
                        if self.progress:
                            self.progress(
                                "assessment_waiting",
                                {
                                    "label": self.label,
                                    "seconds": round(delay, 1),
                                    "reason": error.get("code") or str(response.status_code),
                                },
                            )
                    if (
                        response.status_code not in RETRY_STATUSES
                        or attempt == self.config.max_retries
                    ):
                        break
                    if self._rate.clock() + delay > deadline:
                        raise JudgeUnavailable(
                            f"Decisions requests deferred for server retry delay {delay:.1f}s"
                        )
                if response.is_error:
                    raise JudgeError(
                        f"Decisions HTTP {response.status_code} ({error.get('code') or error.get('type') or 'unknown'}): {error.get('message') or response.reason_phrase}; request {response.headers.get('x-request-id', 'unknown')}"
                    )
                self._rate.success()
                body = response.json()
        except (httpx.HTTPError, ValueError) as error:
            raise JudgeError(f"Decisions request failed: {error}") from error
        return body, self._bill_usage(body, payload)

    def ask(
        self, text: AssessmentInput, questions: list[Question]
    ) -> tuple[dict[str, float | None], int]:
        """Return values by question name and the input tokens billed."""
        body, tokens = self._request(text, [question_payload(q) for q in questions])
        by_name = {question.name: question for question in questions}
        values: dict[str, float | None] = {question.name: None for question in questions}
        for answer in body.get("answers", []):
            question = by_name.get(str(answer.get("name")))
            if question:
                try:
                    values[question.name] = value(question, answer)
                except (KeyError, TypeError, ValueError):
                    values[question.name] = None
        return values, tokens

    def choose(
        self, text: AssessmentInput, question: ChoiceQuestion
    ) -> tuple[dict[str, float | None], int]:
        body, tokens = self._request(text, [question_payload(question)])
        missing = {key: None for key, _ in question.choices}
        for answer in body.get("answers", []):
            if answer.get("name") != question.name or answer.get("type") != "choice":
                continue
            try:
                rows = answer["probabilities"]
                values = {row["value"]: float(row["probability"]) for row in rows}
                if (
                    set(values) != set(missing)
                    or len(rows) != len(values)
                    or any(not math.isfinite(v) or not 0 <= v <= 1 for v in values.values())
                    or not math.isclose(sum(values.values()), 1.0, abs_tol=0.01)
                ):
                    return missing, tokens
                return {key: probability for key, probability in values.items()}, tokens
            except (KeyError, ValueError, TypeError):
                return missing, tokens
        return missing, tokens

    def choose_many(self, text, questions):
        if not 1 <= len(questions) <= 400:
            raise ValueError("A categorical batch requires 1–400 questions")
        body, tokens = self._request(
            text + "\n\nCandidate evidence:\nQuestions are independently scoped.",
            [question_payload(q) for q in questions],
        )
        returned = {}
        duplicates = set()
        for item in body.get("answers", []):
            if not isinstance(item, dict):
                continue
            name = item.get("name")
            if not isinstance(name, str):
                continue
            if name in returned:
                duplicates.add(name)
            returned[name] = item
        result = {}
        for question in questions:
            answer = returned.get(question.name, {})
            result[question.name] = None
            if answer.get("type") != "choice" or question.name in duplicates:
                continue
            try:
                if type(answer["confidence"]) not in (int, float) or any(
                    type(row["probability"]) not in (int, float) for row in answer["probabilities"]
                ):
                    continue
                probabilities = {
                    r["value"]: float(r["probability"]) for r in answer["probabilities"]
                }
                confidence = float(answer["confidence"])
                expected = {v for v, _ in question.choices}
                if (
                    len(answer["probabilities"]) != len(expected)
                    or set(probabilities) != expected
                    or answer["choice"] not in expected
                    or any(
                        not math.isfinite(v) or not 0 <= v <= 1
                        for v in [confidence, *probabilities.values()]
                    )
                    or not math.isclose(sum(probabilities.values()), 1, abs_tol=0.01)
                ):
                    continue
                result[question.name] = ChoiceAnswer(answer["choice"], probabilities, confidence)
            except (KeyError, ValueError, TypeError):
                continue
        return result, tokens

    def _request_error(self, response):
        error = {}
        if response.is_error:
            try:
                error = response.json().get("error", {})
            except ValueError:
                error = {}
            if not isinstance(error, dict):
                error = {}
            if (
                error.get("code")
                in {
                    "credit_balance_exhausted",
                    "insufficient_quota",
                    "billing_hard_limit_reached",
                    "monthly_budget_exceeded",
                }
                or error.get("type") == "insufficient_quota"
            ):
                message = (
                    f"Decisions quota exhausted ({error.get('code')}): {error.get('message', '')}"
                )
                self._unavailable = message
                raise JudgeUnavailable(message)
        if response.status_code in (401, 403):
            message = f"OpenAI rejected the Decisions API key ({response.status_code}); check {self.config.api_key.sources()}"
            self._unavailable = message
            raise JudgeUnavailable(message)
        return error

    def _bill_usage(self, body, payload):
        usage = body.get("usage") or {}
        details = usage.get("input_tokens_details") or {}
        tokens = int(
            usage.get("input_tokens")
            or usage.get("total_tokens")
            or len(json.dumps(payload["input"])) // 4
        )
        cached = int(details.get("cached_tokens") or 0)
        writes = int(details.get("cache_write_tokens") or 0)
        ttl = details.get("cache_write_tokens_details") or {}
        long_writes = int(ttl.get("ttl_12h_tokens") or 0)
        short_writes = int(ttl.get("ttl_30m_tokens", writes - long_writes) or 0)
        if min(tokens, cached, writes, short_writes, long_writes) < 0 or (
            short_writes + long_writes != writes or cached + writes > tokens
        ):
            raise JudgeError("Decisions returned inconsistent input usage")
        portions = {
            "ordinary_tokens": tokens - cached - writes,
            "cached_tokens": cached,
            "cache_write_tokens": writes,
            "cache_write_30m_tokens": short_writes,
            "cache_write_12h_tokens": long_writes,
        }
        rates = self.config
        usd = (
            portions["ordinary_tokens"] * rates.usd_per_million_input_tokens
            + cached * rates.usd_per_million_cached_tokens
            + short_writes * rates.usd_per_million_cache_write_30m_tokens
            + long_writes * rates.usd_per_million_cache_write_12h_tokens
        ) / 1_000_000
        if tokens > rates.long_context_threshold:
            usd *= rates.long_context_multiplier
        with self._session_lock:
            for field in self.usage_totals:
                self.usage_totals[field] += portions[field]
        return BilledTokens(tokens, usd, portions)
