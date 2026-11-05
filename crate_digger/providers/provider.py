"""The track provider protocol: a service holding tracks to link to."""

from __future__ import annotations

from dataclasses import dataclass, field
from threading import Lock
from typing import ClassVar

from pydantic import Field

from crate_digger.genres.models import GenreTerm
from crate_digger.models.tracklist import TrackRef
from crate_digger.plugins import Kind, Plugin, PluginConfig


class ProviderConfig(PluginConfig):
    # A candidate scoring below this (0-100) is no match.
    match_threshold: int = 85
    # A track without a match is searched again only after this many days, unless forced.
    search_cooldown_days: int = 7
    # Missing covers and portraits have a shorter retry interval than ordinary link searches.
    artwork_cooldown_hours: float = Field(default=12, ge=0)
    # How many tracks from the top of the queue `links match` covers.
    queue_tracks: int = Field(default=50, ge=0)
    error_cooldown_hours: float = 1
    # Legacy name retained for saved config: prefer other providers for automatic playback.
    fallback_only: bool = False
    # None uses enrichment.lookup_budget, independently for each provider.
    lookup_budget: int | None = Field(default=None, ge=0, le=500)


@dataclass(frozen=True)
class Candidate:
    """One track in a provider's search results."""

    external_id: str
    url: str
    title: str
    artists: list[str] = field(default_factory=list)
    version: str = ""
    provenance: dict[str, str] = field(default_factory=dict)
    artwork_url: str | None = None
    embed_url: str | None = None
    playback_mode: str | None = None
    genres: list[GenreTerm] | None = None


class Provider[Config: ProviderConfig](Plugin):
    """Searches a provider's catalogue. A provider never writes to the database."""

    kind: ClassVar[Kind] = "provider"
    config: Config
    # Opt in only when catalogue sessions can safely be used by separate workers.
    lookup_workers: ClassVar[int] = 1

    def search(self, track: TrackRef) -> list[Candidate]:
        raise NotImplementedError


class ReferenceResolver:
    """Resolve source references, optionally falling back to a provider's upload search."""

    search_without_references: ClassVar[bool] = False

    def resolve(
        self, track: TrackRef, references: list[dict], budget: LookupBudget | None = None
    ) -> Candidate | None:
        """Return a source-backed link, None for a confirmed miss, or raise on failure."""
        raise NotImplementedError


class DownloadSessionProvider:
    """Optional account hand-off to a downloader, through private stdin only.

    The provider owns sign-in and refresh. Never persist or expose the returned credentials.
    """

    def download_session(self) -> dict[str, str]:
        raise NotImplementedError


class LookupDeferred(Exception):
    """The optional enrichment request budget is exhausted."""


class LookupUnavailable(Exception):
    """This recording is unavailable for the current provider account or territory."""


@dataclass
class LookupBudget:
    limit: int
    used: int = 0
    _lock: Lock = field(default_factory=Lock, init=False, repr=False, compare=False)

    def take(self, count: int = 1) -> None:
        with self._lock:
            if self.used + count > self.limit:
                raise LookupDeferred
            self.used += count


@dataclass(frozen=True)
class PersonArtwork:
    external_id: str
    name: str
    url: str | None


class TrackArtworkProvider:
    """Optional cover lookup by an already matched identity, without catalogue or person search."""

    def track_artwork(self, external_id: str, budget: LookupBudget | None = None) -> str | None:
        raise NotImplementedError


class GenreProvider:
    """Optional verified-recording genre metadata; each HTTP request consumes the budget."""

    genre_priority: ClassVar[int] = 0

    def track_genres(self, external_id: str, budget: LookupBudget) -> list[GenreTerm]:
        raise NotImplementedError


class ArtworkProvider:
    """Optional artwork lookup; implementations account for each catalogue request."""

    def search_artwork(self, track: TrackRef, budget: LookupBudget) -> list[Candidate]:
        raise NotImplementedError

    def person_artwork(self, name: str, budget: LookupBudget) -> PersonArtwork | None:
        raise NotImplementedError

    def person_artwork_from_tracks(
        self, name: str, track_ids: list[str], budget: LookupBudget
    ) -> PersonArtwork | None:
        """Optionally corroborate a person against already-matched catalogue tracks."""
        return self.person_artwork(name, budget)


@dataclass(frozen=True)
class PersonCandidate:
    external_id: str
    name: str
    profile_url: str
    artwork_url: str | None = None


class PersonSearch:
    """Optional explicit catalogue person search; never writes local taste or collections."""

    def search_people(self, query: str, limit: int = 10) -> list[PersonCandidate]:
        raise NotImplementedError

    def person_url(self, external_id: str) -> str | None:
        raise NotImplementedError


@dataclass(frozen=True)
class PersonBiography:
    text: str
    source: str = ""


class BiographyProvider:
    """Optional biographies for an already verified catalogue identity."""

    biography_fallback: ClassVar[bool] = False

    def person_biography(self, external_id: str, budget: LookupBudget) -> PersonBiography | None:
        raise NotImplementedError
