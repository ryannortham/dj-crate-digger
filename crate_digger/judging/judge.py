"""The cached judge: answers questions about tracks, caching each answer by its exact input."""

from __future__ import annotations

import hashlib
import threading
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any, cast

from crate_digger.app.progress import Progress
from crate_digger.db import Database
from crate_digger.db.judgements import MISSING
from crate_digger.judging.backend import JudgeBackend, JudgeError, JudgeUnavailable
from crate_digger.judging.inputs import AssessmentInput
from crate_digger.judging.questions import ChoiceQuestion, Question

OPERATION_FAILURES: ContextVar[dict[str, str] | None] = ContextVar("judge_failures", default=None)


@dataclass
class Judge:
    """Answers questions about tracks, caching each answer by its exact input.

    offline: answer from the cache only. persist: write new answers to the cache.
    progress: receives 'judging' events while ask_many runs.
    Once the backend reports itself unavailable (such as a rejected key), later questions get
    None without a request.
    """

    db: Database
    backend: JudgeBackend
    offline: bool = False
    persist: bool = True
    workers: int = 8
    progress: Progress | None = None
    tokens: int = 0
    requests: int = 0
    billed_usd: float = 0.0
    usage: dict[str, int] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    unavailable: str | None = None
    operation_failures: dict[str, str] | None = field(
        default_factory=OPERATION_FAILURES.get, repr=False
    )
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def input_hash(self, question: Question | ChoiceQuestion, text: AssessmentInput) -> str:
        material = self.backend.cache_material(question, text)
        return hashlib.sha256(material.encode()).hexdigest()

    def ask(
        self, track_id: int | None, text: AssessmentInput, questions: list[Question]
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
                    values[question.name] = cast(float | None, cached)
        if not missing:
            return values
        self.unavailable = self.unavailable or (self.operation_failures or {}).get(
            self.backend.name
        )
        if self.offline or self.unavailable:
            return values | {question.name: None for question in missing}
        try:
            if hasattr(self.backend, "progress"):
                self.backend.progress = self.progress
            answers, tokens = self.backend.ask(text, missing)
        except JudgeUnavailable as error:
            with self._lock:
                self.errors.append(str(error))
                self.unavailable = self.unavailable or str(error)
                if self.operation_failures is not None:
                    self.operation_failures[self.backend.name] = self.unavailable
            return values | {question.name: None for question in missing}
        except JudgeError as error:
            with self._lock:
                self.errors.append(str(error))
            return values | {question.name: None for question in missing}
        with self._lock:
            self._record_usage(tokens)
        values |= answers
        for question in missing:
            if answers.get(question.name) is None and self.progress:
                self.progress(
                    "assessment_unanswered",
                    {"track_id": track_id, "question": question.name},
                )
        if self.persist:
            share = tokens // len(missing)
            with self.db.connect() as conn:
                for question in missing:
                    self.db.judgements.put(
                        conn,
                        self.input_hash(question, text),
                        track_id=track_id,
                        model=self.backend.model,
                        question=question.name,
                        value=answers.get(question.name),
                        input_tokens=share,
                    )
        return values

    def choose(self, text: AssessmentInput, question: ChoiceQuestion) -> dict[str, float | None]:
        """Cache a whole batch distribution atomically in the existing scalar-answer store."""
        base = self.input_hash(question, text)
        hashes = {
            key: hashlib.sha256(f"{base}:{key}".encode()).hexdigest() for key, _ in question.choices
        }
        missing = {key: None for key in hashes}
        with self.db.connect() as conn:
            cached = {key: self.db.judgements.get(conn, h) for key, h in hashes.items()}
        if all(v is not MISSING and v is not None for v in cached.values()):
            return cast(dict[str, float | None], cached)
        self.unavailable = self.unavailable or (self.operation_failures or {}).get(
            self.backend.name
        )
        if self.offline or self.unavailable:
            return missing
        try:
            answers, tokens = self.backend.choose(text, question)
        except JudgeUnavailable as error:
            self.errors.append(str(error))
            self.unavailable = self.unavailable or str(error)
            if self.operation_failures is not None:
                self.operation_failures[self.backend.name] = self.unavailable
            return missing
        except JudgeError as error:
            self.errors.append(str(error))
            return missing
        self._record_usage(tokens)
        values = {key: answers.get(key) for key in hashes}
        if self.persist:
            with self.db.connect() as conn:
                for key, h in hashes.items():
                    self.db.judgements.put(
                        conn,
                        h,
                        track_id=None,
                        model=self.backend.model,
                        question=question.name,
                        value=values[key],
                        input_tokens=tokens // len(hashes),
                    )
        return values

    def ask_many(
        self,
        requests: Sequence[tuple[int | None, AssessmentInput, list[Question]]],
        *,
        weights: list[int] | None = None,
        offset: int = 0,
        total: int | None = None,
        scope: str = "candidates",
        on_result=None,
    ) -> list[dict[str, float | None]]:
        """Run ask() for (track_id, text, questions) requests concurrently, in order."""
        weights = weights if weights is not None else [1] * len(requests)
        if len(weights) != len(requests):
            raise ValueError("Each assessment request needs a progress weight")
        total = total if total is not None else sum(weights)
        done = offset
        reported = offset
        results = [{} for _ in requests]

        def report():
            if self.progress:
                self.progress(
                    "judging",
                    {
                        "label": self.backend.label,
                        "done": done,
                        "total": total,
                        "requests": self.requests,
                        "scope": scope,
                    },
                )

        def complete(index, answer):
            nonlocal done, reported
            results[index] = answer
            if on_result:
                on_result(index, answer)
            done += weights[index]
            if done - reported >= max(1, total // 100) or done == total:
                report()
                reported = done

        report()
        if self.offline:
            batch_hashes = getattr(self.backend, "input_hashes", None)
            with self.db.read() as conn:
                for index, (_, text, questions) in enumerate(requests):
                    hashes = (
                        batch_hashes(questions, text)
                        if batch_hashes
                        else [self.input_hash(q, text) for q in questions]
                    )
                    cached = self.db.judgements.get_many(conn, hashes)
                    complete(
                        index,
                        {q.name: cached.get(h) for q, h in zip(questions, hashes, strict=True)},
                    )
        else:
            with self.backend.session(), ThreadPoolExecutor(max_workers=self.workers) as pool:
                pending = {pool.submit(self.ask, *request): i for i, request in enumerate(requests)}
                for future in as_completed(pending):
                    complete(pending[future], future.result())
        return results

    @property
    def available(self) -> bool:
        return self.backend.available()

    def _record_usage(self, tokens):
        self.tokens += tokens
        self.requests += 1
        self.billed_usd += getattr(tokens, "usd", self.backend.cost(tokens))
        for key, count in getattr(tokens, "portions", {}).items():
            self.usage[key] = self.usage.get(key, 0) + count

    def spend(self) -> dict[str, Any]:
        return {
            **self.usage,
            "requests": self.requests,
            "input_tokens": self.tokens,
            "usd": round(self.billed_usd, 4),
            "usd_exact": self.billed_usd,
            "errors": len(self.errors),
            "first_error": self.errors[0] if self.errors else None,
            "unavailable": self.unavailable,
        }
