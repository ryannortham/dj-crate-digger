"""The set source protocol, its declared signals and the limits every source shares."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import ClassVar

from crate_digger.app.progress import Progress
from crate_digger.models.tracklist import Tracklist
from crate_digger.plugins import ConfigModel, Kind, Plugin, PluginConfig


class FetchConfig(ConfigModel):
    """Limits for `sets fetch`, applied to each source."""

    max_anchor_artists: int = 10
    anchor_cooldown_productive_hours: int = 168
    anchor_cooldown_empty_hours: int = 336
    anchor_cooldown_error_hours: int = 24
    blocked_backoff_hours: int = 24


@dataclass(frozen=True)
class Signal:
    """A per-track value a source reports, such as a play count.

    It becomes the learned feature `feature` as log(1 + value), starting at weight `prior`, and
    is shown as `fact_label` in facts and as `card_label` on the evidence card.
    """

    source: str
    name: str
    feature: str
    fact_label: str
    card_label: str
    prior: float = 0.0


@dataclass
class SearchResult:
    tracklists: list[Tracklist] = field(default_factory=list)
    # One per person searched: {"artist", "outcome": productive|empty|blocked|aborted, ...}.
    checks: list[dict] = field(default_factory=list)
    blocked: bool = False
    reason: str = ""


class SetSource(Plugin):
    """Finds tracklists played by people (anchors), and loads one tracklist by URL."""

    kind: ClassVar[Kind] = "source"
    signals: ClassVar[tuple[Signal, ...]] = ()
    # Regular expressions for URLs `sets add` routes to this source.
    url_patterns: ClassVar[tuple[str, ...]] = ()

    def __init__(self, config: PluginConfig, headed: bool = False, duos: Sequence[str] = ()):
        """headed: a visible browser may wait for the owner (CLI only). duos: names kept whole
        when splitting curators, such as 'Chase & Status'."""
        super().__init__(config)
        self.headed = headed
        self.duos = tuple(duos)

    def handles(self, url: str) -> bool:
        return any(re.match(pattern, url) for pattern in self.url_patterns)

    def search(
        self,
        people: list[str],
        known_urls: set[str],
        stop_after: int,
        progress: Progress | None = None,
    ) -> SearchResult:
        """Search each person in order, stopping once stop_after have yielded tracklists.

        Skip tracklists whose URL is known. A challenge ends the search with blocked set.
        """
        raise NotImplementedError

    def fetch(self, url: str) -> Tracklist:
        raise NotImplementedError
