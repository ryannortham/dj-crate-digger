"""The collection protocol and the library settings every collection shares."""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar

from pydantic import Field

from crate_digger.models.owned import ListeningEntry, OwnedTrack
from crate_digger.plugins import ConfigModel, Kind, Plugin


class LibraryConfig(ConfigModel):
    ignored_artists: list[str] = Field(default_factory=list)
    ignored_genres: list[str] = Field(default_factory=list)


@dataclass
class CollectionRead:
    tracks: list[OwnedTrack]
    # What was read, for progress and results, e.g. "master_db: /path/master.db".
    source: str
    # None means unavailable, not an empty/deleted history.
    history: list[ListeningEntry] | None = None
    library_id: str | None = None
    captured_at: str | None = None
    snapshot_id: str | None = None


class CollectionSource(Plugin):
    """A collection of owned tracks. It only reads: sources are never opened for writing."""

    kind: ClassVar[Kind] = "collection"

    @property
    def instance_id(self) -> str:
        """Ownership identity; legacy local collections retain their plugin name."""
        return self.name

    @property
    def collection_label(self) -> str:
        return self.label

    def describe(self) -> str:
        """What read() would read, for dry runs."""
        raise NotImplementedError

    def read(self) -> CollectionRead:
        """Every track the collection holds; raises when the collection cannot be read."""
        raise NotImplementedError
