"""A track as one collection holds it, after the plugin has converted its own quirks."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class OwnedTrack:
    """rating is 0-5 stars, bpm is in beats per minute and location is a plain file path."""

    collection: str
    artist: str
    title: str
    location: str | None = None
    genre: str | None = None
    bpm: float | None = None
    key: str | None = None
    year: int | None = None
    date_added: str | None = None
    play_count: int | None = None
    rating: int | None = None
