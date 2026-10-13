from collections.abc import Callable
from typing import Any, Protocol

from crate_digger.models import CandidatePayload, CurationDecision


class Curator(Protocol):
    def evaluate_batch(self, candidates: list[CandidatePayload]) -> dict[int, CurationDecision]:
        """Evaluate a batch of candidates and return decisions keyed by candidate_id."""
        ...


class Extractor(Protocol):
    def extract_with_stats(self, progress: Callable[[int, int, str], None] | None = None) -> Any:
        """Run the extraction process and return a result containing discoveries and stats."""
        ...


class Loader(Protocol):
    db: Any

    def authenticate(self) -> None:
        """Authenticate with the loading target."""
        ...

    def sync(self, dry_run: bool = False) -> int:
        """Sync approved tracks to the target."""
        ...

    def lookup_candidates(
        self,
        candidates: list[int],
        dry_run: bool = False,
        progress: Callable[[str, dict[str, object]], None] | None = None,
        force: bool = False,
    ) -> int:
        """Enrich candidates with data from the loader."""
        ...

    def sync_entity_metadata(self, name: str) -> tuple[str | None, str | None]: ...
