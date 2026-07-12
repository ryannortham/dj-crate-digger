from __future__ import annotations

from datetime import UTC, datetime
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
    discovered_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class CandidatePayload(BaseModel):
    model_config = ConfigDict(frozen=True)

    candidate_id: int
    artist: str
    title: str
    discovery_count: int = 0
    set_count: int = 0
    selectors: list[str] = Field(default_factory=list)
    tracklist_titles: list[str] = Field(default_factory=list)
    genres: list[str] = Field(default_factory=list)
    matched_remixers: list[dict[str, Any]] = Field(default_factory=list)
    recent_contexts: list[dict[str, Any]] = Field(default_factory=list)
    artist_priority_score: float = 0.0

    # Feedback data
    track_net_feedback: int = 0
    producer_net_feedback: int = 0
    selector_net_feedback: int = 0
    scorecard: dict[str, Any] = Field(default_factory=dict)

    @classmethod
    def from_db_row(
        cls,
        row: dict[str, Any],
        signal: dict[str, Any],
        artist_priority: float,
        feedback: dict[str, int] | None = None,
    ) -> CandidatePayload:
        feedback = feedback or {}
        return cls(
            candidate_id=row["id"],
            artist=row["artist"],
            title=row["title"],
            set_count=int(signal["set_count"]),
            selectors=signal["selectors"],
            tracklist_titles=signal["tracklist_titles"],
            matched_remixers=signal["matched_remixers"],
            artist_priority_score=artist_priority,
            track_net_feedback=feedback.get("track", 0),
            producer_net_feedback=feedback.get("producer", 0),
            selector_net_feedback=feedback.get("selector", 0),
            discovery_count=row["discovery_count"],
            genres=signal["genres"],
            recent_contexts=signal.get("recent_contexts", []),
        )


class CurationDecision(BaseModel):
    model_config = ConfigDict(frozen=True)

    approved: bool
    score: int
    reason: str
    tags: list[str]
    risk_flags: list[str]
    scorecard: dict[str, Any] = Field(default_factory=dict)
    prompt_version: str | None = None
    model_id: str | None = None


class CurationResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    candidate_id: int
    artist: str
    title: str
    discovery_count: int
    decision: CurationDecision
