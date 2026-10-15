"""The cached judge: answers questions about tracks, caching each answer by its exact input."""

from __future__ import annotations

import hashlib
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any

from crate_digger.app.progress import Progress
from crate_digger.db import Database
from crate_digger.db.judgements import MISSING
from crate_digger.integrations.openai_decisions.client import DecisionsClient, DecisionsError
from crate_digger.judging.questions import Question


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
    progress: Progress | None = None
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
