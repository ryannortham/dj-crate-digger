"""Collection sync: owned tracks from rekordbox plus a scan of the music folder."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from crate_digger.app.config import AppConfig, LibraryConfig
from crate_digger.app.progress import Progress
from crate_digger.collection.filters import ignored
from crate_digger.db import Database
from crate_digger.integrations.music_folder.scan import scan_music_folder
from crate_digger.integrations.rekordbox.library import RekordboxTrack, parse_master_db, parse_xml
from crate_digger.integrations.rekordbox.source import select_rekordbox_source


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
        and not ignored(mapped.artist, mapped.genre, library)
    ]
    return kept, {"kind": kind, "path": str(original)}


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
