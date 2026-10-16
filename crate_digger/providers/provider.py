"""The track provider protocol: a service holding tracks to link to, and maybe playlists."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import ClassVar

from crate_digger.models.tracklist import TrackRef
from crate_digger.plugins import Kind, Plugin, PluginConfig


class ProviderConfig(PluginConfig):
    # A candidate scoring below this (0-100) is no match.
    match_threshold: int = 85
    # A track without a match is searched again only after this many days, unless forced.
    search_cooldown_days: int = 7
    # How many tracks from the top of the queue `links match` and `playlist sync` cover.
    queue_tracks: int = 50
    error_cooldown_hours: float = 1
    # Resolve only tracks lacking a link from another enabled, non-fallback provider.
    fallback_only: bool = False


@dataclass(frozen=True)
class Candidate:
    """One track in a provider's search results."""

    external_id: str
    url: str
    title: str
    artists: list[str] = field(default_factory=list)
    version: str = ""
    provenance: dict[str, str] = field(default_factory=dict)


class Provider(Plugin):
    """Searches a provider's catalogue. A provider never writes to the database."""

    kind: ClassVar[Kind] = "provider"
    config: ProviderConfig

    def search(self, track: TrackRef) -> list[Candidate]:
        raise NotImplementedError


class ReferenceResolver:
    """Resolve source-provided references, rather than search a catalogue by name."""

    def resolve(self, track: TrackRef, references: list[dict]) -> Candidate | None:
        """Return a source-backed link, None for a confirmed miss, or raise on failure."""
        raise NotImplementedError


class PlaylistTarget:
    """A provider capability: one named playlist the owner reviews from."""

    @property
    def playlist_name(self) -> str:
        raise NotImplementedError

    def sync(self, ordered_ids: list[str], name: str, dry_run: bool = False) -> dict:
        """Make the named playlist hold exactly these IDs in order; return the playlist name,
        how many were added and removed, and its size. A dry run changes nothing."""
        raise NotImplementedError
