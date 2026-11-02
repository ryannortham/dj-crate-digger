"""Readable lines for progress events, shared by the CLI, run records and the review page."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

Progress = Callable[[str, dict[str, Any]], None]

LINES = {
    "genres_categorised": "Genres: {assigned} assigned, {withheld} left blank, {pending} pending from {done} recordings",
    "stage_started": "{name}: started",
    "stage_progress": "{name}: {detail}",
    "stage_finished": "{name}: {status}",
    "dig_prefetch_failed": "Could not queue the next dig: {error}",
    "dig_selector_preparing": "{label}: preparing sets for {artist}",
    "dig_selector_prepared": "{artist}: {count} sets prepared",
    "connection_checking": "Testing {label} connection…",
    "connection_checked": "{label}: {message}",
    "person_artwork": "{label}: photo {outcome}, {name} {error}",
    "artwork_phase": "{label}: {detail}",
    "artwork_enriched": "Artwork: {used}/{budget} catalogue requests, {failed} failed, {deferred} deferred ({seconds}s)",
    "artwork_failed": "Artwork deferred: {error}",
    "run_started": "Task started.",
    "run_finished": "Task finished: {status}.",
    "run_failed": "Task failed: {error}",
    "run_interrupted": "Interrupted before completion.",
    "media_backfill": "{label}: media references {outcome}: {url}",
    "identity_repaired": "Identity repair complete; backup: {backup}",
    "step": "== {name} ==",
    "collection_read": "Read {tracks} tracks from {label} ({source})",
    "collection_reading": "Reading your {label} collection…",
    "set_imported": "Imported selected set {done}/{total}: {title} ({tracks} tracks)",
    "collection_failed": "Could not read {label}, keeping its previous tracks: {error}",
    "plan_chosen": "Searching {label}: {count} people in plan order, stopping once "
    "{stop_after} yield sets",
    "feed_read": "{label} feed {feed}: {outcome}, {tracks} tracks",
    "artist_start": "{artist}: searching",
    "search_results": "{artist}: {found} tracklists found",
    "source_retry": "Retrying {target} once: {reason}",
    "source_challenge_wait": "Waiting up to {seconds}s for automatic source verification: {url}",
    "source_challenge_cleared": "Source verification completed: {url}",
    "set_skipped": "  skipped, {reason}: {url}",
    "set_loading": "  loading {url}",
    "set_loaded": "  stored {tracks} tracks: {title}",
    "artist_done": "{artist}: {loaded} loaded, {known} already stored, {old} too old, "
    "{undated} undated",
    "blocked": "Blocked by {label}: {reason}",
    "aborted": "Stopped: {reason}",
    "assessment_unanswered": "Track {track_id}: {question} assessment returned no answer; "
    "cached until input changes.",
    "judging": "Judging with {label}: {done}/{total} ({requests} new requests)",
    "assessment_waiting": "{label}: waiting {seconds}s before retrying ({reason})",
    "assessment_retrying": "Retrying {count} unanswered assessments once",
    "eval_model": "Leave-one-out fit of {model} over {reviews} reviews",
    "link_matched": "{label} {done}/{total}: {outcome}, {track} {error}",
    "login": "{message}",
    "login_cancelled": "Sign-in cancelled.",
}


@dataclass
class Stage:
    """Scope ordinary progress events and publish factual stage summaries."""

    progress: Progress | None
    id: str
    name: str
    summary: dict[str, Any] = field(default_factory=dict)
    status: str = "done"

    def __call__(self, event: str, payload: dict[str, Any]) -> None:
        if self.progress:
            self.progress(event, payload | {"stage_id": self.id})

    def update(self, **summary: Any) -> None:
        self.summary.update(summary)
        self("stage_progress", {"name": self.name, "detail": "", **self.summary})


@contextmanager
def stage(progress: Progress | None, stage_id: str, name: str):
    current = Stage(progress, stage_id, name)
    current("stage_started", {"name": name})
    try:
        yield current
    except Exception as error:
        current("stage_finished", {"name": name, "status": "failed", "error": str(error)})
        raise
    else:
        current("stage_finished", {"name": name, "status": current.status, **current.summary})


def describe(event: str, payload: dict[str, Any]) -> str:
    """One readable progress line; unknown events fall back to their raw fields."""
    try:
        return LINES[event].format(**payload)
    except KeyError:
        detail = " ".join(f"{k}={v}" for k, v in payload.items() if isinstance(v, str | int))
        return f"{event} {detail}".strip()
