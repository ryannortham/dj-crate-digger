from __future__ import annotations

from abc import ABC, abstractmethod

from crate_digger.models import Discovery


class BaseExtractor(ABC):
    source: str

    @abstractmethod
    def extract(self) -> list[Discovery]:
        """Return standardised discoveries."""
