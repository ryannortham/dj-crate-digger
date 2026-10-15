"""Readable lines for progress events, shared by the CLI, run records and the review page."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

Progress = Callable[[str, dict[str, Any]], None]

LINES = {
    "step": "== {name} ==",
    "rekordbox_read": "Read {tracks} tracks from rekordbox ({source}: {path})",
    "library_scanned": "Scanned {tracks} audio files in {path}",
    "plan_chosen": "Searching 1001tracklists: {count} people in plan order, stopping once "
    "{stop_after} yield sets",
    "artist_start": "{artist}: searching",
    "search_results": "{artist}: {found} tracklists found",
    "set_skipped": "  skipped, {reason}: {url}",
    "set_loading": "  loading {url}",
    "set_loaded": "  stored {tracks} tracks: {title}",
    "artist_done": "{artist}: {loaded} loaded, {known} already stored, {old} too old, "
    "{undated} undated",
    "blocked": "Blocked by 1001tracklists, backing off: {reason}",
    "aborted": "Stopped: {reason}",
    "judging": "Judging with Decisions: {done}/{total} ({requests} new requests)",
    "eval_model": "Leave-one-out fit of {model} over {reviews} reviews",
    "tidal_matched": "Tidal {done}/{total}: {outcome}, {track}",
    "tidal_playlist": "Tidal playlist {playlist}: {add} to add, {remove} to remove",
    "login": "{message}",
}


def describe(event: str, payload: dict[str, Any]) -> str:
    """One readable progress line; unknown events fall back to their raw fields."""
    try:
        return LINES[event].format(**payload)
    except KeyError:
        detail = " ".join(f"{k}={v}" for k, v in payload.items() if isinstance(v, str | int))
        return f"{event} {detail}".strip()
