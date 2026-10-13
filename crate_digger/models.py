from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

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
    media_references: dict[str, str] = Field(default_factory=dict)
    release_date: str | None = None
    bpm: float | None = Field(default=None, gt=0)
    key: str | None = None
    discovered_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    parser_method: str = "discovery-input"
    parser_version: str = "1"
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    verification_status: Literal["unverified", "parsed", "verified", "rejected"] = "parsed"
