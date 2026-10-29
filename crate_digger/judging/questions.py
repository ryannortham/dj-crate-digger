"""Questions the judge answers about tracks, independent of any backend."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

ASSESSMENT_POLICY = (
    "Find music new to me using my collection and listening history as the main evidence "
    "of fit. Familiar artists alone are weak support. Disfavour mainstream crossover hits "
    "and familiar-hit reworks without broadly penalising artists I collect. Prefer relevant "
    "discoveries over redundant versions; novelty alone is insufficient."
)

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


ACTIVITY_FIT = Question(
    "fit",
    "Should this song be recommended to this owner? Use the supplied taste and evidence.",
)


def intent_question(intent: str) -> Question:
    return Question(
        "intent",
        f"How well does this track suit this request: {intent!r}? Judge from the evidence only.",
        "score",
        FIVE_LEVELS,
    )


@dataclass(frozen=True)
class ChoiceQuestion:
    """A single comparison over one exact, shared population; probabilities are batch-relative."""

    name: str
    instructions: str
    choices: tuple[tuple[str, str], ...]

    def __post_init__(self):
        values = [value for value, _ in self.choices]
        if not 2 <= len(values) <= 255 or len(set(values)) != len(values):
            raise ValueError("A choice requires between 2 and 255 unique options")


@dataclass(frozen=True)
class ChoiceAnswer:
    """Keep the selected choice, distribution and API confidence as distinct evidence."""

    choice: str
    probabilities: dict[str, float]
    confidence: float
