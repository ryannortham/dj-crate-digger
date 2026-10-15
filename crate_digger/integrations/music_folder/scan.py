"""Scanning the music folder's audio tags."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from mutagen import File

from crate_digger.app.config import LibraryConfig
from crate_digger.collection.filters import ignored


@dataclass(frozen=True)
class LibraryTrack:
    artist: str
    title: str
    path: str
    year: str | None = None
    genre: str | None = None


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


def _read_tags(path: Path) -> LibraryTrack | None:
    audio = File(path, easy=True)
    if audio is None or not audio.tags:
        return None
    artist = _tag(audio.tags, ["artist", "artists", "albumartist"])
    title = _tag(audio.tags, ["title"])
    if not artist or not title:
        return None
    return LibraryTrack(
        artist=artist,
        title=title,
        path=str(path),
        year=_tag(audio.tags, ["date", "year"]),
        genre=_tag(audio.tags, ["genre"]),
    )


def scan_music_folder(library: LibraryConfig) -> list[LibraryTrack]:
    """Tagged audio files under the music folder, skipping ignored artists and genres."""
    allowed = {extension.lower() for extension in library.extensions}
    tracks = []
    for path in library.music_path.rglob("*"):
        if not path.is_file() or path.suffix.lower() not in allowed:
            continue
        try:
            track = _read_tags(path)
        except Exception:
            continue
        if track and not ignored(track.artist, track.genre, library):
            tracks.append(track)
    return tracks
