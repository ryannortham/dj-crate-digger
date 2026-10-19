"""Reading rekordbox libraries: a copied master.db through pyrekordbox, or the XML export."""

from __future__ import annotations

import contextlib
import io
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse
from xml.etree import ElementTree

from crate_digger.models.owned import ListeningEntry


@dataclass(frozen=True)
class RekordboxTrack:
    artist: str
    title: str
    genre: str | None = None
    year: int | None = None
    bpm: float | None = None
    date_added: str | None = None
    play_count: int = 0
    rating: int = 0
    key: str | None = None
    location: str | None = None
    source_id: str | None = None
    credits: tuple[tuple[str, str], ...] = ()


def location_to_path(location: str | None) -> str | None:
    if not location:
        return None
    parsed = urlparse(location)
    return unquote(parsed.path if parsed.scheme == "file" else location)


def _as_int(value: object) -> int | None:
    try:
        return int(str(value)) if value not in (None, "") else None
    except ValueError:
        return None


def _as_float(value: object) -> float | None:
    try:
        return float(str(value)) if value not in (None, "") else None
    except ValueError:
        return None


def parse_master_db(path: Path) -> list[RekordboxTrack]:
    from pyrekordbox import Rekordbox6Database

    with contextlib.redirect_stdout(io.StringIO()):
        db = Rekordbox6Database(path=str(path), db_dir=str(path.parent))
        try:
            tracks = [_content_to_track(content) for content in db.get_content()]
        finally:
            db.close()
    return [track for track in tracks if track]


def parse_history(path: Path) -> list[ListeningEntry]:
    """Read only the copied database; row creation/update timestamps are not play times."""
    from pyrekordbox import Rekordbox6Database
    from sqlalchemy import text

    with contextlib.redirect_stdout(io.StringIO()):
        db = Rekordbox6Database(path=str(path), db_dir=str(path.parent))
        try:
            db.session.execute(text("PRAGMA query_only=ON"))
            rows = db.session.execute(
                text(
                    "SELECT s.ID, s.HistoryID, s.ContentID, s.TrackNo, h.DateCreated, h.Name "
                    "FROM djmdSongHistory s JOIN djmdHistory h ON h.ID=s.HistoryID "
                    "WHERE h.Attribute=0 AND h.rb_local_deleted=0 AND s.rb_local_deleted=0"
                )
            ).mappings()
            return [history_entry(dict(row)) for row in rows]
        finally:
            db.close()


def history_entry(row: dict) -> ListeningEntry:
    raw = str(row["DateCreated"] or "")
    # Local native HISTORY dates corroborate session creation. Imported/renamed or
    # conflicting histories retain raw evidence without asserting an actual play date.
    day = raw[:10]
    try:
        date.fromisoformat(day)
        if not str(row["Name"]).startswith(f"HISTORY {day}"):
            day = None
    except ValueError:
        day = None
    return ListeningEntry(
        str(row["ID"]),
        str(row["HistoryID"]),
        str(row["ContentID"]),
        int(row["TrackNo"] or 0),
        day,
        raw or None,
        "session_day" if day else "unknown",
    )


def _content_to_track(content: Any) -> RekordboxTrack | None:
    artist = getattr(content, "ArtistName", None)
    title = getattr(content, "Title", None)
    if not artist or not title:
        return None
    # The database stores BPM in hundredths; the XML export stores it as is.
    bpm = _as_float(getattr(content, "BPM", None))
    stock_date = getattr(content, "StockDate", None)
    return RekordboxTrack(
        artist=str(artist),
        title=str(title),
        genre=getattr(content, "GenreName", None),
        year=_as_int(getattr(content, "ReleaseYear", None)),
        bpm=bpm / 100 if bpm else None,
        date_added=str(stock_date)[:10] if stock_date else None,
        play_count=_as_int(getattr(content, "DJPlayCount", None)) or 0,
        rating=_as_int(getattr(content, "Rating", None)) or 0,
        key=getattr(content, "KeyName", None),
        location=getattr(content, "FolderPath", None),
        source_id=str(content.ID) if getattr(content, "ID", None) is not None else None,
        credits=((str(content.RemixerName), "remix"),)
        if getattr(content, "RemixerName", None)
        else (),
    )


def parse_xml(path: Path) -> list[RekordboxTrack]:
    tracks: list[RekordboxTrack] = []
    for element in ElementTree.parse(path).getroot().findall(".//TRACK"):
        attrib = element.attrib
        if not attrib.get("Artist") or not attrib.get("Name"):
            continue
        tracks.append(
            RekordboxTrack(
                artist=attrib["Artist"],
                title=attrib["Name"],
                genre=attrib.get("Genre"),
                year=_as_int(attrib.get("Year")),
                bpm=_as_float(attrib.get("AverageBpm")),
                date_added=attrib.get("DateAdded"),
                play_count=_as_int(attrib.get("PlayCount")) or 0,
                rating=_as_int(attrib.get("Rating")) or 0,
                key=attrib.get("Tonality"),
                location=location_to_path(attrib.get("Location")),
                source_id=attrib.get("TrackID"),
                credits=((attrib["Remixer"], "remix"),) if attrib.get("Remixer") else (),
            )
        )
    return tracks
