"""Bounded native collection wire contract (version 1); no vendor parsing or IO."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from crate_digger.collection.source import CollectionRead
from crate_digger.models.owned import ListeningEntry, OwnedTrack


class Wire(BaseModel):
    model_config = ConfigDict(extra="ignore", strict=True, allow_inf_nan=False)

    @model_validator(mode="before")
    @classmethod
    def version_integer(cls, data):
        if (
            isinstance(data, dict)
            and "schema_version" in data
            and type(data["schema_version"]) is not int
        ):
            raise ValueError("Schema version must be an integer")
        return data


class Library(Wire):
    collection_id: str
    label: str
    capabilities: list[str]
    available: bool
    error: str | None


class Enumeration(Wire):
    schema_version: Literal[1]
    host_id: str
    collections: list[Library] = Field(max_length=1000)

    @model_validator(mode="after")
    def identities(self):
        UUID(self.host_id)
        ids = [item.collection_id for item in self.collections]
        for value in ids:
            UUID(value)
        if len(set(ids)) != len(ids):
            raise ValueError("Host returned duplicate collection identities")
        return self


class Track(Wire):
    source_id: str = Field(min_length=1, max_length=1024)
    artist: str = Field(min_length=1)
    title: str = Field(min_length=1)
    location: str | None = None
    genre: str | None = None
    bpm: float | None = Field(default=None, ge=0, le=1000, allow_inf_nan=False)
    key: str | None = None
    year: int | None = Field(default=None, ge=0, le=9999)
    date_added: str | None = None
    play_count: int | None = Field(default=None, ge=0)
    rating: int | None = Field(default=None, ge=0, le=5)
    credits: list[list[str]] = Field(default_factory=list)

    @model_validator(mode="after")
    def credit_pairs(self):
        if self.date_added is not None:
            date.fromisoformat(self.date_added)
        if any(len(pair) != 2 or not all(pair) for pair in self.credits):
            raise ValueError("Credits require name/role pairs")
        return self


class History(Wire):
    entry_id: str = Field(min_length=1, max_length=1024)
    session_id: str = Field(min_length=1, max_length=1024)
    source_track_id: str = Field(min_length=1, max_length=1024)
    position: int = Field(ge=0)
    played_on: str | None
    raw_date: str | None
    date_precision: Literal["unknown", "session_day"]

    @model_validator(mode="after")
    def precision(self):
        if self.played_on is not None:
            date.fromisoformat(self.played_on)
        if (self.played_on is None) != (self.date_precision == "unknown"):
            raise ValueError("Date precision disagrees with played_on")
        return self


class Source(Wire):
    description: str
    modified_at: str | None
    fallback: bool


def utc(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() != timedelta(0):
        raise ValueError("Capture time must include the UTC timezone")
    return parsed


class Snapshot(Wire):
    schema_version: Literal[1]
    host_id: str
    collection_id: str
    snapshot_id: str
    captured_at: str
    source: Source
    tracks: list[Track] = Field(max_length=500_000)
    history: list[History] | None = Field(max_length=2_000_000)

    @model_validator(mode="after")
    def complete(self):
        for value in (self.host_id, self.collection_id, self.snapshot_id):
            UUID(value)
        utc(self.captured_at)
        if self.source.modified_at is not None:
            utc(self.source.modified_at)
        for ids in (
            [track.source_id for track in self.tracks],
            [entry.entry_id for entry in self.history or []],
        ):
            if len(ids) != len(set(ids)):
                raise ValueError("Snapshot contains duplicate source identities")
        return self

    def collection_read(
        self, instance: str, host: str, collection: str, previous: str | None = None
    ) -> CollectionRead:
        if (self.host_id, self.collection_id) != (host, collection):
            raise ValueError("Host returned a different collection identity; pair it again")
        if self.source.fallback:
            raise ValueError(
                "Host used a fallback copy; restore the primary library before importing"
            )
        capture = utc(self.captured_at)
        if capture > datetime.now(UTC) + timedelta(minutes=5):
            raise ValueError("Host clock is more than five minutes ahead; correct its clock")
        if previous and capture < utc(previous):
            raise ValueError("Host returned an older snapshot; previous collection retained")
        return CollectionRead(
            tracks=[
                OwnedTrack(
                    collection=instance,
                    **track.model_dump(exclude={"credits"}),
                    credits=tuple((pair[0], pair[1]) for pair in track.credits),
                )
                for track in self.tracks
            ],
            source=self.source.description,
            history=None
            if self.history is None
            else [ListeningEntry(**entry.model_dump()) for entry in self.history],
            library_id=collection,
            captured_at=self.captured_at,
            snapshot_id=self.snapshot_id,
        )
