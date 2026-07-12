from typing import Any, Literal

from pydantic import BaseModel, Field


# Core SSE Event Base
class SSEEvent(BaseModel):
    type: str


# Concrete Events
class SectionStartEvent(SSEEvent):
    type: Literal["section_start"] = "section_start"
    number: int
    title: str


class SuccessEvent(SSEEvent):
    type: Literal["success"] = "success"
    message: str


class TableOutputEvent(SSEEvent):
    type: Literal["table_output"] = "table_output"
    rows: list[dict[str, Any]]
    title: str
    subtitle: str | None = None


class ExtractProgressEvent(SSEEvent):
    type: Literal["extract_progress"] = "extract_progress"
    current: int
    total: int
    prefix: str
    artist: str
    status: str
    event: str
    title: str | None = None
    url: str | None = None
    reason: str | None = None
    loaded: int | None = None
    known: int | None = None
    old: int | None = None
    undated: int | None = None


class ExtractSummaryEvent(SSEEvent):
    type: Literal["extract_summary"] = "extract_summary"
    extracted: int
    stats: dict[str, Any]


class EnrichProgressEvent(SSEEvent):
    type: Literal["enrich_progress"] = "enrich_progress"
    current: int
    total: int
    candidate: str
    status: str


class DecisionPayload(BaseModel):
    approved: bool
    score: float
    reason: str
    tags: list[str]
    risk_flags: list[str]


class CurationProgressEvent(SSEEvent):
    type: Literal["curation_progress"] = "curation_progress"
    current: int
    total: int
    prefix: str
    candidate: str
    decision: DecisionPayload


class CurationSummaryEvent(SSEEvent):
    type: Literal["curation_summary"] = "curation_summary"
    count: int


class TidalLookupProgressEvent(SSEEvent):
    type: Literal["tidal_lookup_progress"] = "tidal_lookup_progress"
    current: int
    total: int
    prefix: str
    candidate: str
    url: str | None
    status: str


class ReportSnapshotEvent(SSEEvent):
    type: Literal["report_snapshot"] = "report_snapshot"
    snapshot: dict[str, Any]


class CompleteEvent(SSEEvent):
    type: Literal["complete"] = "complete"
    summary: dict[str, Any]


class ErrorEvent(SSEEvent):
    type: Literal["error"] = "error"
    message: str
    code: str = "INTERNAL_ERROR"
    details: dict[str, Any] = Field(default_factory=dict)
