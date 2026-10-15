"""Reading rekordbox libraries: a copied master.db through pyrekordbox, or the XML export."""

from __future__ import annotations

import contextlib
import io
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse
from xml.etree import ElementTree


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
            )
        )
    return tracks
