"""Read artist/title filenames without changing audio files or requiring a DJ app import."""

from __future__ import annotations

import os
from pathlib import Path

from crate_digger.collection.source import CollectionRead, CollectionSource
from crate_digger.models.owned import OwnedTrack
from crate_digger.plugins import PluginConfig

AUDIO_SUFFIXES = {".mp3", ".m4a", ".aac", ".flac", ".wav", ".aif", ".aiff", ".ogg", ".opus"}


class FilesConfig(PluginConfig):
    enabled: bool = False


def _raise_walk_error(error: OSError) -> None:
    raise error


class Files(CollectionSource):
    name = "files"
    label = "Collection folder"
    capabilities = ()
    config_model = FilesConfig

    def describe(self) -> str:
        return f"audio files named Artist - Title under {self.library.root}"

    def health(self) -> list[str]:
        if not self.library.root.is_dir():
            return [f"Collection folder not found: {self.library.root}. Check library.root."]
        return []

    def read(self) -> CollectionRead:
        root = self.library.root
        # An unavailable mount must fail, not silently replace the previous copies with none.
        if not root.is_dir():
            raise FileNotFoundError(f"Collection folder not found: {root}")
        tracks = []
        skipped = 0
        for directory, dirs, names in os.walk(root, onerror=_raise_walk_error):
            dirs.sort()
            for name in sorted(names):
                path = Path(directory) / name
                if path.suffix.lower() not in AUDIO_SUFFIXES or path.is_symlink():
                    continue
                artist, separator, title = path.stem.partition(" - ")
                if not separator or not artist.strip() or not title.strip():
                    skipped += 1
                    continue
                tracks.append(
                    OwnedTrack(
                        collection=self.name,
                        artist=artist.strip(),
                        title=title.strip(),
                        location=str(path),
                    )
                )
        return CollectionRead(tracks, f"{root} ({skipped} audio filenames without Artist - Title)")
