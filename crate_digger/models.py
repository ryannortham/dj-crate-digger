from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class LibraryTrack(BaseModel):
    model_config = ConfigDict(frozen=True)

    artist: str
    title: str
    canonical_artist: str
    canonical_title: str
    canonical_key: str
    path: str
    album_artist: str | None = None
    year: str | None = None
    genre: str | None = None
    mtime: float | None = None
    size: int | None = None


class RekordboxTrack(BaseModel):
    model_config = ConfigDict(frozen=True)

    artist: str
    title: str
    canonical_artist: str
    canonical_title: str
    canonical_key: str
    track_id: str | None = None
    genre: str | None = None
    year: int | None = None
    bpm: float | None = None
    date_added: str | None = None
    play_count: int = 0
    rating: int = 0
    key: str | None = None
    comments: str | None = None
    location: str | None = None


class Discovery(BaseModel):
    model_config = ConfigDict(frozen=True)

    artist: str
    title: str
    source: str
    source_url: str
    context: dict[str, Any] = Field(default_factory=dict)
    release_date: str | None = None
    discovered_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class CandidatePayload(BaseModel):
    model_config = ConfigDict(frozen=True)

    candidate_id: int
    artist: str
    title: str
    set_count: int = 0
    selectors: list[str] = Field(default_factory=list)
    tracklist_titles: list[str] = Field(default_factory=list)
    matched_remixers: list[dict[str, Any]] = Field(default_factory=list)
    artist_priority_score: float = 0.0

    @classmethod
    def from_db_row(
        cls, row: dict[str, Any], signal: dict[str, Any], artist_priority: float
    ) -> CandidatePayload:
        return cls(
            candidate_id=row["id"],
            artist=row["artist"],
            title=row["title"],
            set_count=int(signal["set_count"]),
            selectors=list(signal["selectors"]),
            tracklist_titles=list(signal["tracklist_titles"]),
            matched_remixers=list(signal["matched_remixers"]),
            artist_priority_score=artist_priority,
        )


class CurationDecision(BaseModel):
    model_config = ConfigDict(frozen=True)

    approved: bool
    score: int
    reason: str
    tags: list[str]
    risk_flags: list[str]


class CurationResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    candidate_id: int
    artist: str
    title: str
    discovery_count: int
    decision: CurationDecision
