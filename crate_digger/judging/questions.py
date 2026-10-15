"""Questions the judge answers about tracks."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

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
