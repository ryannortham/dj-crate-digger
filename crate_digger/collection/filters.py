"""Filters shared by every collection: the library root and ignored artists and genres."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from crate_digger.collection.source import LibraryConfig
from crate_digger.models.owned import OwnedTrack
from crate_digger.text.normalise import clean_token


def ignored(artist: str, genre: str | None, library: LibraryConfig) -> bool:
    return clean_token(artist) in {clean_token(a) for a in library.ignored_artists} or (
        clean_token(genre or "") in {clean_token(g) for g in library.ignored_genres}
    )


def keep(track: OwnedTrack, library: LibraryConfig) -> OwnedTrack | None:
    """The track with its path mapped, or None when it lies outside the root or is ignored."""
    location = library.map_path(track.location)
    if not location:
        return None
    try:
        Path(location).relative_to(library.root)
    except ValueError:
        return None
    if ignored(track.artist, track.genre, library):
        return None
    return replace(track, location=location)
