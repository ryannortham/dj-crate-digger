"""Version 1 DTOs; independent of any consumer's persistence models."""

from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Identifier = Annotated[str, Field(min_length=1, max_length=1024)]


class DTO(BaseModel):
    model_config = ConfigDict(extra="ignore", strict=True, allow_inf_nan=False)


class Track(DTO):
    source_id: Identifier
    artist: Annotated[str, Field(min_length=1)]
    title: Annotated[str, Field(min_length=1)]
    location: str | None = None
    genre: str | None = None
    bpm: Annotated[float, Field(ge=0, le=1000)] | None = None
    key: str | None = None
    year: Annotated[int, Field(ge=0, le=9999)] | None = None
    date_added: str | None = None
    play_count: Annotated[int, Field(ge=0)] | None = None
    rating: Annotated[int, Field(ge=0, le=5)] | None = None
    credits: list[list[str]] = Field(default_factory=list)

    @field_validator("date_added")
    @classmethod
    def day(cls, value):
        if value is not None:
            date.fromisoformat(value)
        return value

    @field_validator("credits")
    @classmethod
    def credit_pairs(cls, value):
        if any(len(pair) != 2 or not all(pair) for pair in value):
            raise ValueError("credits require name and role")
        return value


class History(DTO):
    entry_id: Identifier
    session_id: Identifier
    source_track_id: Identifier
    position: Annotated[int, Field(ge=0)]
    played_on: str | None = None
    raw_date: str | None = None
    date_precision: Literal["unknown", "session_day"] = "unknown"

    @model_validator(mode="after")
    def precision(self):
        if self.played_on is not None:
            date.fromisoformat(self.played_on)
        if (self.played_on is None) != (self.date_precision == "unknown"):
            raise ValueError("date precision disagrees with played_on")
        return self


def utc(value: str) -> str:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.utcoffset() is None or parsed.utcoffset().total_seconds() != 0:
        raise ValueError("UTC timestamp required")
    return value


class Source(DTO):
    description: str
    modified_at: str | None
    fallback: bool

    @field_validator("modified_at")
    @classmethod
    def timestamp(cls, value):
        return utc(value) if value is not None else None


class Snapshot(DTO):
    schema_version: Literal[1]
    host_id: str
    collection_id: str
    snapshot_id: str
    captured_at: str
    source: Source
    tracks: list[Track]
    history: list[History] | None

    @field_validator("schema_version", mode="before")
    @classmethod
    def version(cls, value):
        if type(value) is not int or value != 1:
            raise ValueError("unsupported schema version")
        return value

    @field_validator("host_id", "collection_id", "snapshot_id")
    @classmethod
    def identity(cls, value):
        UUID(value)
        return value

    @field_validator("captured_at")
    @classmethod
    def timestamp(cls, value):
        return utc(value)

    @model_validator(mode="after")
    def unique(self):
        for rows, key in ((self.tracks, "source_id"), (self.history or [], "entry_id")):
            ids = [getattr(row, key) for row in rows]
            if len(ids) != len(set(ids)):
                raise ValueError("duplicate source identifier")
        return self
