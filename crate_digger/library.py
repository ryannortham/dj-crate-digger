from __future__ import annotations

from pathlib import Path

from mutagen import File

from crate_digger.models import LibraryTrack
from crate_digger.normalise import canonical_key


def _first(value: object) -> str | None:
    if value is None:
        return None
    if isinstance(value, list | tuple):
        return str(value[0]) if value else None
    return str(value)


def _tag(tags: object, names: list[str]) -> str | None:
    if not tags:
        return None
    for name in names:
        try:
            value = tags.get(name)  # type: ignore[attr-defined]
        except AttributeError:
            value = None
        if value:
            return _first(value)
    return None


def read_track(path: Path) -> LibraryTrack | None:
    audio = File(path, easy=True)
    if audio is None or audio.tags is None:
        return None

    artist = _tag(audio.tags, ["artist", "artists", "albumartist"])
    title = _tag(audio.tags, ["title"])
    if not artist or not title:
        return None

    album_artist = _tag(audio.tags, ["albumartist"])
    year = _tag(audio.tags, ["date", "year"])
    genre = _tag(audio.tags, ["genre"])
    stat = path.stat()
    canonical_artist, canonical_title, key = canonical_key(artist, title)
    return LibraryTrack(
        artist=artist,
        title=title,
        album_artist=album_artist,
        year=year,
        genre=genre,
        path=str(path),
        mtime=stat.st_mtime,
        size=stat.st_size,
        canonical_artist=canonical_artist,
        canonical_title=canonical_title,
        canonical_key=key,
    )


def scan_library(root: Path, extensions: list[str]) -> list[LibraryTrack]:
    allowed = {extension.lower() for extension in extensions}
    tracks: list[LibraryTrack] = []
    for path in root.rglob("*"):
        if not path.is_file() or path.suffix.lower() not in allowed:
            continue
        try:
            track = read_track(path)
        except Exception:
            track = None
        if track:
            tracks.append(track)
    return tracks
