"""Collection sync: each enabled collection's owned tracks, merged into the tracks table."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from crate_digger.app.progress import Progress
from crate_digger.collection.filters import ignored
from crate_digger.collection.source import CollectionSource, LibraryConfig
from crate_digger.db import Database, listening, outcomes
from crate_digger.db.owned import LEGACY
from crate_digger.models.owned import OwnedTrack


class CollectionSyncError(RuntimeError):
    pass


def _copies(db: Database, conn, tracks: list[OwnedTrack]) -> dict[int, dict[str, Any]]:
    """Copies by track id; preserve the largest lifetime observation for artist aggregates."""
    copies: dict[int, dict[str, Any]] = {}
    for track in tracks:
        track_id = db.tracks.upsert(
            conn, track.artist, track.title, observation_source=f"collection:{track.collection}"
        )
        fields = asdict(track)
        fields["musical_key"] = fields.pop("key")
        copy = copies.setdefault(track_id, {})
        known_plays = [
            v for v in (copy.get("aggregate_play_count"), track.play_count) if v is not None
        ]
        copy.update({name: value for name, value in fields.items() if value is not None})
        copy["aggregate_play_count"] = max(known_plays) if known_plays else None
        copy.setdefault("observation_dates", []).append(track.date_added)
    return copies


def sync(
    db: Database,
    library: LibraryConfig,
    sources: list[CollectionSource],
    enabled: list[str],
    progress: Progress | None = None,
) -> dict:
    """Replace each source's copies with what it holds now, then recompute ownership.

    enabled lists every enabled collection in config order, which is also metadata precedence.
    A collection that fails to read keeps its previous copies while the others save; the sync
    then raises naming it. Copies of collections no longer enabled are removed, and the
    'legacy' copies from before collections were tracked go once every enabled one has synced.
    """
    notify = progress or (lambda event, payload: None)
    results: dict[str, dict] = {}
    failed: dict[str, str] = {}
    with db.connect() as conn:
        outcomes.configure_collections(conn, enabled)
    for source in sources:
        notify("collection_reading", {"label": source.label})
        try:
            read = source.read()
        except Exception as error:
            failed[source.label] = str(error)
            results[source.name] = {"label": source.label, "status": "failed", "error": str(error)}
            notify("collection_failed", {"label": source.label, "error": str(error)})
            continue
        kept = [track for track in read.tracks if not ignored(track.artist, track.genre, library)]
        with db.connect() as conn:
            copies = _copies(db, conn, kept)
            outcomes.observe_collection(conn, source.name, copies)
            db.owned.replace(conn, source.name, copies)
            ids = {}
            conn.execute("DELETE FROM collection_credits WHERE collection=?", (source.name,))
            for track in kept:
                track_id = db.tracks.upsert(conn, track.artist, track.title)
                if track.source_id:
                    ids[track.source_id] = track_id
                for name, role in track.credits:
                    person = db.people.get_or_create(conn, name)
                    if person is not None:
                        conn.execute(
                            "INSERT OR IGNORE INTO collection_credits VALUES (?, ?, ?, ?)",
                            (source.name, track_id, person, role),
                        )
            history = listening.observe(conn, source.name, read, ids)
        results[source.name] = {
            "label": source.label,
            "status": "done",
            "source": read.source,
            "tracks": len(kept),
            "history": history,
        }
        notify(
            "collection_read", {"label": source.label, "source": read.source, "tracks": len(kept)}
        )
    complete = not failed and set(enabled) <= {source.name for source in sources}
    with db.connect() as conn:
        db.owned.keep_only(conn, enabled if complete else [*enabled, LEGACY])
        owned = db.owned.apply(conn, [*enabled, LEGACY])
    if failed:
        reasons = "; ".join(f"{label}: {error}" for label, error in failed.items())
        raise CollectionSyncError(f"Could not read {reasons}. Other collections were saved.")
    return {"collections": results, "owned_tracks": owned}
