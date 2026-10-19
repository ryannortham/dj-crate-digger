"""The collection protocol and the library settings every collection shares."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar

from pydantic import Field

from crate_digger.models.owned import ListeningEntry, OwnedTrack
from crate_digger.plugins import ConfigModel, Kind, Plugin, PluginConfig


class LibraryConfig(ConfigModel):
    root: Path = Field(default_factory=lambda: Path.home() / "Music" / "Collection")
    ignored_artists: list[str] = Field(default_factory=list)
    ignored_genres: list[str] = Field(default_factory=list)
    preserved_duos: list[str] = Field(default_factory=list)
    # Rewrites path prefixes recorded on another machine, e.g. {"/Users/me/Music": "/music"}.
    path_map: dict[str, str] = Field(default_factory=dict)

    def map_path(self, path: str | None) -> str | None:
        if not path:
            return path
        for source, target in sorted(self.path_map.items(), key=lambda item: -len(item[0])):
            if path.startswith(source):
                return target + path[len(source) :]
        return path


@dataclass
class CollectionRead:
    tracks: list[OwnedTrack]
    # What was read, for progress and results, e.g. "master_db: /path/master.db".
    source: str
    # None means unavailable, not an empty/deleted history.
    history: list[ListeningEntry] | None = None
    library_id: str | None = None


class CollectionSource(Plugin):
    """A collection of owned tracks. It only reads: sources are never opened for writing."""

    kind: ClassVar[Kind] = "collection"

    def __init__(self, config: PluginConfig, library: LibraryConfig):
        super().__init__(config)
        self.library = library

    def describe(self) -> str:
        """What read() would read, for dry runs."""
        raise NotImplementedError

    def read(self) -> CollectionRead:
        """Every track the collection holds; raises when the collection cannot be read."""
        raise NotImplementedError
