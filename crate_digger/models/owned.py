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
    source_id: str | None = None
    credits: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class ListeningEntry:
    """A source history row; dates describe sessions, never inferred playback duration."""

    entry_id: str
    session_id: str
    source_track_id: str
    position: int
    played_on: str | None = None
    raw_date: str | None = None
    date_precision: str = "unknown"
