"""Questions the judge answers about tracks, independent of any backend."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

FIVE_LEVELS = (
    ("Clear mismatch", "The evidence points away from it."),
    ("Unlikely", "Some overlap, but mostly pointing away."),
    ("Uncertain", "Mixed or thin evidence."),
    ("Likely", "Most evidence points towards it."),
    ("Strong", "The evidence clearly points towards it."),
)


@dataclass(frozen=True)
class Question:
    """A yes/no predicate answered as a probability, or a score on the given levels."""

    name: str
    instructions: str
    type: Literal["predicate", "score"] = "predicate"
    levels: tuple[tuple[str, str], ...] = ()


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
