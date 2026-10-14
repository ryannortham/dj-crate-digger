"""Collection sync: owned tracks from rekordbox plus a scan of the music folder."""

from __future__ import annotations

import contextlib
import io
import logging
from collections.abc import Callable
from pathlib import Path

from crate_digger.config import AppConfig, LibraryConfig, RekordboxConfig
from crate_digger.db import Database
from crate_digger.library import scan_library
from crate_digger.models import RekordboxTrack
from crate_digger.normalise import clean_token
from crate_digger.rekordbox import (
    copy_rekordbox_master_db,
    filter_rekordbox_tracks,
    parse_rekordbox_master_db,
    parse_rekordbox_xml,
)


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
            copy = copy_rekordbox_master_db(original, config.copy_dir / original.name)
            if _master_db_passes_check(copy):
                return "master_db", copy, original
        if config.source == "master_db":
            raise FileNotFoundError(f"No readable rekordbox database in {config.db_dir}")
    if config.xml_path.is_file():
        return "xml", config.xml_path, config.xml_path
    raise FileNotFoundError(
        f"No rekordbox database in {config.db_dir} and no XML at {config.xml_path}"
    )


def load_rekordbox_tracks(config: AppConfig) -> tuple[list[RekordboxTrack], dict[str, str]]:
    kind, readable, original = select_rekordbox_source(config.rekordbox)
    if kind == "master_db":
        tracks = parse_rekordbox_master_db(readable, readable.parent)
    else:
        tracks = parse_rekordbox_xml(readable)
    tracks = [_in_library(track, config.library) for track in tracks]
    kept = [track for track in tracks if track is not None]
    filtered = filter_rekordbox_tracks(
        kept, config.library.ignored_artists, config.library.ignored_genres
    )
    return filtered, {"kind": kind, "path": str(original)}


def _in_library(track: RekordboxTrack, library: LibraryConfig) -> RekordboxTrack | None:
    location = library.map_path(track.location)
    if not location:
        return None
    try:
        Path(location).relative_to(library.music_path)
    except ValueError:
        return None
    return track.model_copy(update={"location": location})


def _stars(rating: int) -> int:
    # rekordbox XML stores ratings as 0-255 in steps of 51; the database uses 0-5.
    return round(rating / 51) if rating > 5 else rating


def sync_collection(
    config: AppConfig,
    db: Database,
    scan: bool = True,
    progress: Callable[[str, dict], None] | None = None,
) -> dict:
    notify = progress or (lambda event, payload: None)
    rekordbox_tracks, source = load_rekordbox_tracks(config)
    notify(
        "rekordbox_read",
        {"source": source["kind"], "path": source["path"], "tracks": len(rekordbox_tracks)},
    )
    library_tracks = (
        scan_library(config.library.music_path, config.library.extensions)
        if scan and config.library.music_path.is_dir()
        else []
    )
    notify(
        "library_scanned", {"path": str(config.library.music_path), "tracks": len(library_tracks)}
    )
    ignored = {clean_token(value) for value in config.library.ignored_artists}
    ignored |= {clean_token(value) for value in config.library.ignored_genres}
    with db.connect() as conn:
        db.tracks.clear_owned(conn)
        for track in library_tracks:
            if {clean_token(track.artist), clean_token(track.genre or "")} & ignored:
                continue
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
