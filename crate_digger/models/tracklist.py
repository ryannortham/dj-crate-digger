"""Tracklists as every source returns them: a DJ set, a chart or a playlist, with its tracks."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal


@dataclass
class TrackRef:
    """A track as a source or provider names it."""

    artist: str
    title: str
    external_ids: dict[str, str] = field(default_factory=dict)
    url: str | None = None
    label: str | None = None
    bpm: float | None = None
    key: str | None = None
    isrc: str | None = None
    released: str | None = None


@dataclass
class TracklistEntry:
    position: int
    track: TrackRef
    cue: str = ""
    # Values of the source's declared signals for this track, e.g. {"plays": 2974}.
    signals: dict[str, float | None] = field(default_factory=dict)
    media_references: dict[str, str] = field(default_factory=dict)


Kind = Literal["set", "chart", "playlist"]


@dataclass
class Tracklist:
    """A DJ set, a chart or a curated playlist.

    recorded_at is the ISO date the set was played or the list published; it drives freshness.
    curators are the DJs or authors credited. feed is the followed feed it is an edition of.
    """

    source: str
    url: str
    title: str
    entries: list[TracklistEntry]
    kind: Kind = "set"
    curators: list[str] = field(default_factory=list)
    event: str | None = None
    recorded_at: str | None = None
    genres: list[str] = field(default_factory=list)
    feed: str | None = None


@dataclass(frozen=True)
class TrackLink:
    """A track's match on one provider; no external_id means the last search missed."""

    provider: str
    external_id: str | None
    url: str | None
    score: int | None
    checked_at: str
    evidence: dict | None = None
