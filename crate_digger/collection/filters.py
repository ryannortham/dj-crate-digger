"""Filters shared by every collection: ignored artists and genres."""

from __future__ import annotations

from crate_digger.app.config import LibraryConfig
from crate_digger.text.normalise import clean_token


def ignored(artist: str, genre: str | None, library: LibraryConfig) -> bool:
    return clean_token(artist) in {clean_token(a) for a in library.ignored_artists} or (
        clean_token(genre or "") in {clean_token(g) for g in library.ignored_genres}
    )
