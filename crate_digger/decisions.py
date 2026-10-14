"""OpenAI Decisions API client with per-question judgement caching."""

from __future__ import annotations

import hashlib
import json
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Literal

import httpx

from crate_digger.config import DecisionsConfig
from crate_digger.db import Database
from crate_digger.db.judgements import MISSING

FIVE_LEVELS = (
    ("Clear mismatch", "The evidence points away from it."),
    ("Unlikely", "Some overlap, but mostly pointing away."),
    ("Uncertain", "Mixed or thin evidence."),
    ("Likely", "Most evidence points towards it."),
    ("Strong", "The evidence clearly points towards it."),
)


@dataclass(frozen=True)
class Question:
    name: str
    instructions: str
    type: Literal["predicate", "score"] = "predicate"
    levels: tuple[tuple[str, str], ...] = ()

    def payload(self) -> dict[str, Any]:
        body: dict[str, Any] = {
            "type": self.type,
            "name": self.name,
            "instructions": self.instructions,
        }
        if self.type == "score":
            body["levels"] = [{"label": label, "description": text} for label, text in self.levels]
        return body

    def value(self, answer: dict[str, Any]) -> float | None:
        """Return a 0-1 value, or None for a refusal or unexpected answer."""
        if answer.get("type") == "predicate" and self.type == "predicate":
            return float(answer["probability"])
        if answer.get("type") == "score" and self.type == "score":
            return float(answer["score"]) / (len(self.levels) - 1)
        return None


FIT = Question(
    "fit",
    "Using the taste card, how well does this track fit what this DJ collects and wants to "
    "play? Judge only from the evidence supplied; treat 'avoid' examples as negative signals.",
    "score",
    FIVE_LEVELS,
)


def trait_question(name: str, question: str) -> Question:
    return Question(f"trait_{name}", question)


def intent_question(intent: str) -> Question:
    return Question(
        "intent",
        f"How well does this track suit this request: {intent!r}? Judge from the evidence only.",
        "score",
        FIVE_LEVELS,
    )


class DecisionsError(RuntimeError):
    pass


RETRY_STATUSES = {429, 500, 502, 503, 504}


def _retry_delay(response: httpx.Response, attempt: int) -> float:
    try:
        return min(float(response.headers.get("retry-after", "")), 60.0)
    except ValueError:
        return min(2.0**attempt, 30.0)


class DecisionsClient:
    def __init__(self, config: DecisionsConfig, transport: httpx.BaseTransport | None = None):
        self.config = config
        self.transport = transport

    def ask(self, text: str, questions: list[Question]) -> tuple[dict[str, float | None], int]:
        """Return values by question name and the input tokens billed."""
        key = self.config.api_key.read()
        if not key:
            raise DecisionsError(f"No Decisions API key: set {self.config.api_key.sources()}")
        payload = {
            "model": self.config.model,
            "input": text,
            "questions": [question.payload() for question in questions],
        }
        try:
            with httpx.Client(
                base_url=self.config.base_url,
                timeout=self.config.timeout_seconds,
                transport=self.transport,
            ) as client:
                for attempt in range(self.config.max_retries + 1):
                    response = client.post(
                        "/decisions", headers={"Authorization": f"Bearer {key}"}, json=payload
                    )
                    if (
                        response.status_code not in RETRY_STATUSES
                        or attempt == self.config.max_retries
                    ):
                        break
                    time.sleep(_retry_delay(response, attempt))
                response.raise_for_status()
                body = response.json()
        except (httpx.HTTPError, ValueError) as error:
            raise DecisionsError(f"Decisions request failed: {error}") from error
        by_name = {question.name: question for question in questions}
        values: dict[str, float | None] = {question.name: None for question in questions}
        for answer in body.get("answers", []):
            question = by_name.get(str(answer.get("name")))
            if question:
                try:
                    values[question.name] = question.value(answer)
                except (KeyError, TypeError, ValueError):
                    values[question.name] = None
        usage = body.get("usage") or {}
        tokens = int(usage.get("input_tokens") or usage.get("total_tokens") or len(text) // 4)
        return values, tokens


@dataclass
class Judge:
    """Answers questions about tracks, caching each answer by its exact input.

    offline: answer from the cache only. persist: write new answers to the cache.
    progress: receives 'judging' events while ask_many runs.
    """

    db: Database
    client: DecisionsClient
    offline: bool = False
    persist: bool = True
    workers: int = 8
    progress: Callable[[str, dict[str, Any]], None] | None = None
    tokens: int = 0
    requests: int = 0
    errors: list[str] = field(default_factory=list)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def input_hash(self, question: Question, text: str) -> str:
        material = json.dumps([self.client.config.model, question.payload(), text], sort_keys=True)
        return hashlib.sha256(material.encode()).hexdigest()

    def ask(
        self, track_id: int | None, text: str, questions: list[Question]
    ) -> dict[str, float | None]:
        """Return a value per question; errors and refusals give None, never a default."""
        values: dict[str, float | None] = {}
        missing: list[Question] = []
        with self.db.connect() as conn:
            for question in questions:
                cached = self.db.judgements.get(conn, self.input_hash(question, text))
                if cached is MISSING:
                    missing.append(question)
                else:
                    values[question.name] = cached  # type: ignore[assignment]
        if not missing:
            return values
        if self.offline:
            return values | {question.name: None for question in missing}
        try:
            answers, tokens = self.client.ask(text, missing)
        except DecisionsError as error:
            with self._lock:
                self.errors.append(str(error))
            return values | {question.name: None for question in missing}
        with self._lock:
            self.tokens += tokens
            self.requests += 1
        values |= answers
        if self.persist:
            share = tokens // len(missing)
            with self.db.connect() as conn:
                for question in missing:
                    self.db.judgements.put(
                        conn,
                        self.input_hash(question, text),
                        track_id=track_id,
                        model=self.client.config.model,
                        question=question.name,
                        value=answers.get(question.name),
                        input_tokens=share,
                    )
        return values

    def ask_many(
        self, requests: list[tuple[int, str, list[Question]]]
    ) -> list[dict[str, float | None]]:
        """Run ask() for (track_id, text, questions) requests concurrently, in order."""
        total = len(requests)
        step = max(1, total // 10)
        results = []
        with ThreadPoolExecutor(max_workers=self.workers) as pool:
            for done, result in enumerate(pool.map(lambda r: self.ask(*r), requests), start=1):
                results.append(result)
                if self.progress and (done % step == 0 or done == total):
                    self.progress(
                        "judging", {"done": done, "total": total, "requests": self.requests}
                    )
        return results

    @property
    def available(self) -> bool:
        return bool(self.client.config.api_key.read())

    def spend(self) -> dict[str, Any]:
        rate = self.client.config.usd_per_million_input_tokens
        return {
            "requests": self.requests,
            "input_tokens": self.tokens,
            "usd": round(self.tokens * rate / 1_000_000, 4),
            "errors": len(self.errors),
            "first_error": self.errors[0] if self.errors else None,
        }
