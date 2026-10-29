"""Backend-neutral structured shared evidence; string inputs keep historical semantics."""

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class StructuredInput:
    instructions: str
    data: dict[str, Any]


AssessmentInput = str | StructuredInput


class BilledTokens(int):
    """An integer token count carrying a request-local, cache-aware billing receipt."""

    usd: float
    portions: dict[str, int]

    def __new__(cls, total: int, usd: float, portions: dict[str, int]):
        result = super().__new__(cls, total)
        result.usd = usd
        result.portions = portions
        return result
