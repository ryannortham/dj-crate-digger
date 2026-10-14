from __future__ import annotations

import contextlib
import io
import shutil
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse
from xml.etree import ElementTree

from crate_digger.models import RekordboxTrack
from crate_digger.normalise import (
    ARTIST_SPLIT_RE,
    canonical_key,
    clean_token,
    normalise_artist,
    safe_split_artists,
    split_artist_presentation,
)


def split_rekordbox_artists(artist: str) -> list[str]:
    # First, handle "pres." split
    primary, project = split_artist_presentation(artist)
    artists = [primary]
    if project:
        artists.append(project)

    # Then split by regex for multiple artists
    result = []
    for a in artists:
        result.extend(
            [part.strip() for part in safe_split_artists(a, ARTIST_SPLIT_RE) if part.strip()]
        )
    return result


def canonical_rekordbox_artist(artist: str) -> str:
    return normalise_artist(artist, split_on_joiners=False)


def location_to_path(location: str | None) -> str | None:
    if not location:
        return None
    parsed = urlparse(location)
    if parsed.scheme == "file":
        return unquote(parsed.path)
    return unquote(location)


def _as_int(value: object) -> int | None:
    if value in (None, ""):
        return None
    try:
        return int(str(value))
    except (TypeError, ValueError):
        return None


def _as_float(value: object) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(str(value))
    except (TypeError, ValueError):
        return None


def _as_date(value: object) -> str | None:
    if value in (None, ""):
        return None
    return str(value)[:10]


def filter_rekordbox_tracks(
    tracks: list[RekordboxTrack],
    ignored_artists: list[str],
    ignored_genres: list[str],
) -> list[RekordboxTrack]:
    ignored_artist_keys = {clean_token(artist) for artist in ignored_artists}
    ignored_genre_keys = {clean_token(genre) for genre in ignored_genres}
    return [
        track
        for track in tracks
        if clean_token(track.artist) not in ignored_artist_keys
        and clean_token(track.genre or "") not in ignored_genre_keys
    ]


def _int_attr(element: ElementTree.Element, name: str) -> int | None:
    value = element.attrib.get(name)
    if value in (None, ""):
        return None
    try:
        return int(str(value))
    except ValueError:
        return None


def _float_attr(element: ElementTree.Element, name: str) -> float | None:
    value = element.attrib.get(name)
    if value in (None, ""):
        return None
    try:
        return float(str(value))
    except ValueError:
        return None


def copy_rekordbox_master_db(source: Path, destination: Path) -> Path:
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, destination)
    return destination


def parse_rekordbox_master_db(
    path: Path,
    db_dir: Path,
    music_path: Path | None = None,
) -> list[RekordboxTrack]:
    try:
        from pyrekordbox import Rekordbox6Database
    except ImportError as error:  # pragma: no cover - depends on local installation
        raise RuntimeError("pyrekordbox is required to read rekordbox master.db") from error

    tracks: list[RekordboxTrack] = []
    with contextlib.redirect_stdout(io.StringIO()):
        db = Rekordbox6Database(path=str(path), db_dir=str(db_dir))
        try:
            for content in db.get_content():
                track = _content_to_track(content)
                if track is None:
                    continue
                if music_path and not track.location:
                    continue
                if music_path and track.location:
                    try:
                        Path(track.location).relative_to(music_path)
                    except ValueError:
                        continue
                tracks.append(track)
        finally:
            db.close()
    return tracks


def _content_to_track(content: Any) -> RekordboxTrack | None:
    artist = getattr(content, "ArtistName", None)
    title = getattr(content, "Title", None)
    if not artist or not title:
        return None

    canonical_artist, canonical_title, key = canonical_key(
        str(artist), str(title), split_artist_joiners=False
    )
    # The database stores BPM in hundredths; the XML export stores it as is.
    bpm = _as_float(getattr(content, "BPM", None))
    return RekordboxTrack(
        track_id=str(getattr(content, "ID", "") or ""),
        artist=str(artist),
        title=str(title),
        genre=getattr(content, "GenreName", None),
        year=_as_int(getattr(content, "ReleaseYear", None)),
        bpm=bpm / 100 if bpm else None,
        date_added=_as_date(getattr(content, "StockDate", None)),
        play_count=_as_int(getattr(content, "DJPlayCount", None)) or 0,
        rating=_as_int(getattr(content, "Rating", None)) or 0,
        key=getattr(content, "KeyName", None),
        comments=getattr(content, "Commnt", None),
        location=getattr(content, "FolderPath", None),
        canonical_artist=canonical_artist,
        canonical_title=canonical_title,
        canonical_key=key,
    )


def parse_rekordbox_xml(path: Path) -> list[RekordboxTrack]:
    root = ElementTree.parse(path).getroot()
    tracks: list[RekordboxTrack] = []
    for element in root.findall(".//TRACK"):
        artist = element.attrib.get("Artist")
        title = element.attrib.get("Name")
        if not artist or not title:
            continue

        canonical_artist, canonical_title, key = canonical_key(
            artist, title, split_artist_joiners=False
        )
        tracks.append(
            RekordboxTrack(
                track_id=element.attrib.get("TrackID"),
                artist=artist,
                title=title,
                genre=element.attrib.get("Genre"),
                year=_int_attr(element, "Year"),
                bpm=_float_attr(element, "AverageBpm"),
                date_added=element.attrib.get("DateAdded"),
                play_count=_int_attr(element, "PlayCount") or 0,
                rating=_int_attr(element, "Rating") or 0,
                key=element.attrib.get("Tonality"),
                comments=element.attrib.get("Comments"),
                location=location_to_path(element.attrib.get("Location")),
                canonical_artist=canonical_artist,
                canonical_title=canonical_title,
                canonical_key=key,
            )
        )
    return tracks
