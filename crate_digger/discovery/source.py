"""The tracklist source protocol, feeds, declared signals and limits every source shares."""

from __future__ import annotations

import re
from collections.abc import Sequence
from contextlib import nullcontext
from dataclasses import dataclass, field
from typing import ClassVar

from pydantic import Field

from crate_digger.app.progress import Progress
from crate_digger.models.tracklist import Kind, Tracklist
from crate_digger.plugins import ConfigModel, Plugin, PluginConfig
from crate_digger.plugins import Kind as PluginKind


class FetchConfig(ConfigModel):
    """Limits for `tracklists fetch`, applied to each source."""

    max_search_targets: int = 14
    search_target_cooldown_productive_hours: int = 168
    search_target_cooldown_empty_hours: int = 168
    search_target_cooldown_error_hours: int = 168
    # A followed feed is read again only after this long.
    feed_cooldown_hours: int = 24
    search_cache_hours: int = Field(default=24, ge=1)
    selector_skip_cooldown_hours: int = Field(default=168, ge=1)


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


@dataclass(frozen=True)
class Feed:
    """A chart or playlist a source publishes again and again, such as a genre's top 100."""

    source: str
    id: str
    label: str
    kind: Kind = "chart"


class SourceBlocked(RuntimeError):
    """A challenge page or rate limit: the source stops and backs off."""


@dataclass
class SearchResult:
    tracklists: list[Tracklist] = field(default_factory=list)
    # One per person searched: {"artist", "outcome": productive|empty|blocked|aborted, ...}.
    checks: list[dict] = field(default_factory=list)
    blocked: bool = False
    reason: str = ""


class TracklistSource(Plugin):
    """Finds tracklists: DJ sets, charts and playlists.

    Capabilities say how: "people" searches people (search targets) for their tracklists, "feeds"
    offers feeds the owner can follow and reads their current edition, and "url" loads one
    tracklist from a link.
    """

    kind: ClassVar[PluginKind] = "source"
    signals: ClassVar[tuple[Signal, ...]] = ()
    # Regular expressions for URLs `tracklists add` routes to this source.
    url_patterns: ClassVar[tuple[str, ...]] = ()
    verification_url: ClassVar[str | None] = None

    def __init__(self, config: PluginConfig, headed: bool = False, duos: Sequence[str] = ()):
        """headed: a visible browser may wait for the owner (CLI only). duos: names kept whole
        when splitting curators, such as 'Chase & Status'."""
        super().__init__(config)
        self.headed = headed
        self.duos = tuple(duos)

    def handles(self, url: str) -> bool:
        return any(re.match(pattern, url) for pattern in self.url_patterns)

    @staticmethod
    def canonical_url(url: str) -> str:
        """Source identity; default preserves every parameter and fragment."""
        return url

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
        """The tracklist at this URL (capability "url")."""
        raise NotImplementedError

    def prepare(
        self,
        person: str,
        known_urls: set[str],
        cached: dict[str, Tracklist],
        progress: Progress | None = None,
    ) -> SearchResult:
        """Discover complete sets without importing them. Sources may reuse cached pages."""
        return self.search([person], known_urls, 1, progress)

    def prepare_session(self):
        """Scope resources shared by the pending selectors in one preparation pass."""
        return nullcontext()

    def feeds(self) -> list[Feed]:
        """Every feed this source offers (capability "feeds")."""
        raise NotImplementedError

    def read_feed(self, feed: str) -> Tracklist:
        """The feed's current edition, with a URL unique to that edition and feed set.

        Raises SourceBlocked on a challenge page.
        """
        raise NotImplementedError
