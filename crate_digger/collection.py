"""Collection sync: owned tracks from rekordbox plus a scan of the music folder."""

from __future__ import annotations

import contextlib
import io
import logging
import shutil
from dataclasses import dataclass, replace
from pathlib import Path

from mutagen import File

from crate_digger.config import AppConfig, LibraryConfig, RekordboxConfig
from crate_digger.db import Database
from crate_digger.normalise import clean_token
from crate_digger.progress import Progress
from crate_digger.rekordbox import RekordboxTrack, parse_master_db, parse_xml


@dataclass(frozen=True)
class LibraryTrack:
    artist: str
    title: str
    path: str
    year: str | None = None
    genre: str | None = None


def _master_db_passes_check(path: Path) -> bool:
    logging.getLogger("pyrekordbox").setLevel(logging.ERROR)
    try:
        from pyrekordbox import Rekordbox6Database
        from sqlalchemy import text

        with contextlib.redirect_stdout(io.StringIO()):
            database = Rekordbox6Database(path=str(path), db_dir=str(path.parent))
        try:
            return database.session.execute(text("PRAGMA quick_check")).scalar() == "ok"
        finally:
            database.close()
    except Exception:
        return False


def select_rekordbox_source(config: RekordboxConfig) -> tuple[str, Path, Path]:
    """Return (kind, readable copy or file, original) for the newest healthy library.

    Databases are copied before opening so the originals are never opened at all.
    """
    if config.source != "xml":
        candidates = [config.db_dir / "master.db", *config.db_dir.glob("master.backup*.db")]
        existing = [path for path in candidates if path.is_file()]
        for original in sorted(existing, key=lambda path: path.stat().st_mtime, reverse=True):
            copy = config.copy_dir / original.name
            copy.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(original, copy)
            if _master_db_passes_check(copy):
                return "master_db", copy, original
        if config.source == "master_db":
            raise FileNotFoundError(f"No readable rekordbox database in {config.db_dir}")
    if config.xml_path.is_file():
        return "xml", config.xml_path, config.xml_path
    raise FileNotFoundError(
        f"No rekordbox database in {config.db_dir} and no XML at {config.xml_path}"
    )


def _ignored(artist: str, genre: str | None, library: LibraryConfig) -> bool:
    return clean_token(artist) in {clean_token(a) for a in library.ignored_artists} or (
        clean_token(genre or "") in {clean_token(g) for g in library.ignored_genres}
    )


def _in_library(track: RekordboxTrack, library: LibraryConfig) -> RekordboxTrack | None:
    location = library.map_path(track.location)
    if not location:
        return None
    try:
        Path(location).relative_to(library.music_path)
    except ValueError:
        return None
    return replace(track, location=location)


def load_rekordbox_tracks(config: AppConfig) -> tuple[list[RekordboxTrack], dict[str, str]]:
    kind, readable, original = select_rekordbox_source(config.rekordbox)
    tracks = parse_master_db(readable) if kind == "master_db" else parse_xml(readable)
    library = config.library
    kept = [
        mapped
        for track in tracks
        if (mapped := _in_library(track, library))
        and not _ignored(mapped.artist, mapped.genre, library)
    ]
    return kept, {"kind": kind, "path": str(original)}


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
        if track and not _ignored(track.artist, track.genre, library):
            tracks.append(track)
    return tracks


def _stars(rating: int) -> int:
    # rekordbox XML stores ratings as 0-255 in steps of 51; the database uses 0-5.
    return round(rating / 51) if rating > 5 else rating


def sync(config: AppConfig, db: Database, progress: Progress | None = None) -> dict:
    """Replace the owned flags with what rekordbox and the music folder hold now."""
    notify = progress or (lambda event, payload: None)
    rekordbox_tracks, source = load_rekordbox_tracks(config)
    notify(
        "rekordbox_read",
        {"source": source["kind"], "path": source["path"], "tracks": len(rekordbox_tracks)},
    )
    music_path = config.library.music_path
    library_tracks = scan_music_folder(config.library) if music_path.is_dir() else []
    notify("library_scanned", {"path": str(music_path), "tracks": len(library_tracks)})
    with db.connect() as conn:
        db.tracks.clear_owned(conn)
        for track in library_tracks:
            db.tracks.upsert(
                conn,
                track.artist,
                track.title,
                owned=True,
                genre=track.genre,
                year=int(track.year[:4]) if track.year and track.year[:4].isdigit() else None,
                location=track.path,
            )
        for track in rekordbox_tracks:
            db.tracks.upsert(
                conn,
                track.artist,
                track.title,
                owned=True,
                genre=track.genre,
                bpm=track.bpm,
                musical_key=track.key,
                year=track.year,
                date_added=track.date_added,
                play_count=track.play_count,
                rating=_stars(track.rating),
                location=track.location,
            )
        owned = conn.execute("SELECT COUNT(*) FROM tracks WHERE owned = 1").fetchone()[0]
    return {
        "rekordbox_source": source,
        "rekordbox_tracks": len(rekordbox_tracks),
        "library_tracks": len(library_tracks),
        "owned_tracks": owned,
    }
