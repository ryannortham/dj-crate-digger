"""The music folder as a collection: tagged audio files under the library root."""

from __future__ import annotations

from pathlib import Path

from mutagen import File
from pydantic import Field

from crate_digger.collection.source import CollectionRead, CollectionSource
from crate_digger.models.owned import OwnedTrack
from crate_digger.plugins import PluginConfig


class MusicFolderConfig(PluginConfig):
    extensions: list[str] = Field(default_factory=lambda: [".m4a", ".mp4", ".flac", ".mp3"])


def _tag(tags: object, names: list[str]) -> str | None:
    for name in names:
        try:
            value = tags.get(name)  # type: ignore[attr-defined]
        except AttributeError:
            value = None
        if isinstance(value, list | tuple):
            value = value[0] if value else None
        if value:
            return str(value)
    return None


def _read_tags(path: Path) -> OwnedTrack | None:
    audio = File(path, easy=True)
    if audio is None or not audio.tags:
        return None
    artist = _tag(audio.tags, ["artist", "artists", "albumartist"])
    title = _tag(audio.tags, ["title"])
    if not artist or not title:
        return None
    year = _tag(audio.tags, ["date", "year"])
    return OwnedTrack(
        collection=MusicFolder.name,
        artist=artist,
        title=title,
        location=str(path),
        genre=_tag(audio.tags, ["genre"]),
        year=int(year[:4]) if year and year[:4].isdigit() else None,
    )


def scan(root: Path, extensions: list[str]) -> list[OwnedTrack]:
    """Tagged audio files under root with one of the extensions."""
    allowed = {extension.lower() for extension in extensions}
    tracks = []
    for path in root.rglob("*"):
        if not path.is_file() or path.suffix.lower() not in allowed:
            continue
        try:
            track = _read_tags(path)
        except Exception:
            continue
        if track:
            tracks.append(track)
    return tracks


class MusicFolder(CollectionSource):
    name = "music_folder"
    label = "music folder"
    capabilities = ("genre", "year")
    config_model = MusicFolderConfig
    moved_keys = {"library.extensions": "collections.music_folder.extensions"}
    config: MusicFolderConfig

    def describe(self) -> str:
        return f"audio files under {self.library.root}"

    def health(self) -> list[str]:
        if self.library.root.is_dir():
            return []
        return [
            f"Music folder {self.library.root} does not exist: set library.root in config.yaml, "
            "or disable collections.music_folder."
        ]

    def read(self) -> CollectionRead:
        root = self.library.root
        if not root.is_dir():
            raise FileNotFoundError(f"No music folder at {root}")
        return CollectionRead(scan(root, self.config.extensions), str(root))
