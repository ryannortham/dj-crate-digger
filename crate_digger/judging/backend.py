"""The judge backend protocol: a model that answers questions about text or structured evidence."""

from __future__ import annotations

import hashlib
from contextlib import AbstractContextManager, nullcontext
from typing import ClassVar

from crate_digger.app.progress import Progress
from crate_digger.judging.inputs import AssessmentInput
from crate_digger.judging.questions import ChoiceAnswer, ChoiceQuestion, Question
from crate_digger.plugins import Kind, Plugin


class JudgeError(RuntimeError):
    pass


class JudgeUnavailable(JudgeError):
    """Every request would fail, e.g. the key was rejected: stop asking for this operation."""


class JudgeBackend(Plugin):
    """Answers questions with values from 0 to 1. One backend is active at a time."""

    kind: ClassVar[Kind] = "judge"
    max_concurrency: int = 8
    progress: Progress | None = None

    def session(self) -> AbstractContextManager[object]:
        """Keep optional transport resources alive for a group of requests."""
        return nullcontext()

    @property
    def model(self) -> str:
        """The model answering, stored with each cached judgement."""
        raise NotImplementedError

    def available(self) -> bool:
        """Whether ask() can be called, e.g. a key is set."""
        raise NotImplementedError

    def cache_material(self, question: Question | ChoiceQuestion, text: AssessmentInput) -> str:
        """Everything that determines an answer; cached judgements are keyed by its hash."""
        raise NotImplementedError

    def input_hashes(self, questions: list[Question], text: AssessmentInput) -> list[str]:
        return [
            hashlib.sha256(self.cache_material(q, text).encode()).hexdigest() for q in questions
        ]

    def ask(
        self, text: AssessmentInput, questions: list[Question]
    ) -> tuple[dict[str, float | None], int]:
        """Values by question name (None for a refusal) and the input tokens billed.

        Backends may return BilledTokens with a request-local cost and usage portions.

        Raises JudgeError when the request fails.
        """
        raise NotImplementedError

    def choose(
        self, text: AssessmentInput, question: ChoiceQuestion
    ) -> tuple[dict[str, float | None], int]:
        """One distribution over the exact options; unsupported backends fail explicitly."""
        raise JudgeError(f"{self.label} does not support choice questions")

    def choose_many(
        self, text: AssessmentInput, questions: list[ChoiceQuestion]
    ) -> tuple[dict[str, ChoiceAnswer | None], int]:
        """Batch categorical work independently of taste assessment and its caches."""
        raise JudgeError(f"{self.label} does not support batched choice questions")

    def cost(self, input_tokens: int) -> float:
        """Fallback ordinary-input estimate; billed receipts supply cache-aware costs."""
        return 0.0
