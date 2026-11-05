"""Backend-neutral genre observations, owner policy and stable input material."""

from __future__ import annotations

import hashlib
import json
import unicodedata
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from crate_digger.text.validation import display_name

MIN_TRACK_CONFIDENCE = 0.09


def accepted_confidence(confidence: object) -> bool:
    return isinstance(confidence, int | float) and confidence > MIN_TRACK_CONFIDENCE


def accepted_assignment(basis: str, detail: dict) -> bool:
    if basis != "contextual_inference":
        return True
    return accepted_confidence(detail.get("confidence"))


def key(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def serial(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def digest(value: object) -> str:
    return hashlib.sha256(serial(value).encode()).hexdigest()


@dataclass(frozen=True)
class GenreTerm:
    name: str
    external_id: str = ""
    parent: str = ""
    specific: bool = False


class GenrePolicy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool = True
    automatic_admission: bool = True
    minimum_recordings: int = Field(default=5, ge=1, le=10000)
    minimum_artists: int = Field(default=2, ge=1, le=1000)
    agreement_providers: int = Field(default=2, ge=2, le=20)
    model_questions: int = Field(default=200, ge=0, le=2000)


class BucketInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=120)
    state: Literal["active", "retired"] = "active"
    kind: Literal["musical", "organisational"] = "musical"

    @field_validator("name", mode="before")
    @classmethod
    def validate_name(cls, value: object) -> str:
        return display_name(value, limit=120, label="Genre name")
