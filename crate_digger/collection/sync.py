"""Collection sync: each enabled collection's owned tracks, merged into the tracks table."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from crate_digger.app.progress import Progress
from crate_digger.collection.filters import ignored
from crate_digger.collection.source import CollectionRead, CollectionSource, LibraryConfig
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


def replace_read(
    db: Database, conn, name: str, read: CollectionRead, library: LibraryConfig
) -> tuple[int, dict]:
    """Replace one complete validated library and its accepted capture atomically."""
    if read.captured_at:
        from crate_digger.collection.host_protocol import utc

        row = conn.execute(
            "SELECT i.*,h.status FROM collection_instances i JOIN collection_hosts h "
            "ON h.id=i.connection_id WHERE i.id=?",
            (name,),
        ).fetchone()
        if row is None or not row["enabled"] or row["status"] != "connected":
            raise ValueError("Collection was disconnected or disabled during import")
        if row["last_capture"] and utc(read.captured_at) < utc(row["last_capture"]):
            raise ValueError("An older capture cannot replace the current library")
        conn.execute(
            "UPDATE collection_instances SET last_capture=?,snapshot_id=?,error=NULL WHERE id=?",
            (read.captured_at, read.snapshot_id, name),
        )
    kept = [track for track in read.tracks if not ignored(track.artist, track.genre, library)]
    copies = _copies(db, conn, kept)
    outcomes.observe_collection(conn, name, copies)
    db.owned.replace(conn, name, copies)
    ids = {}
    conn.execute("DELETE FROM collection_credits WHERE collection=?", (name,))
    for track in kept:
        track_id = db.tracks.upsert(conn, track.artist, track.title)
        if track.source_id:
            ids[track.source_id] = track_id
        for person_name, role in track.credits:
            person = db.people.get_or_create(conn, person_name)
            if person is not None:
                conn.execute(
                    "INSERT OR IGNORE INTO collection_credits VALUES (?, ?, ?, ?)",
                    (name, track_id, person, role),
                )
    return len(kept), listening.observe(conn, name, read, ids)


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
        notify("collection_reading", {"label": source.collection_label})
        try:
            read = source.read()
            with db.connect() as conn:
                conn.execute("BEGIN IMMEDIATE")
                count, history = replace_read(db, conn, source.instance_id, read, library)
        except Exception as error:
            failed[source.collection_label] = str(error)
            results[source.instance_id] = {
                "label": source.collection_label,
                "status": "failed",
                "error": str(error),
            }
            notify("collection_failed", {"label": source.collection_label, "error": str(error)})
            with db.connect() as conn:
                conn.execute(
                    "UPDATE collection_instances SET error=? WHERE id=?",
                    (str(error), source.instance_id),
                )
            continue
        results[source.instance_id] = {
            "label": source.collection_label,
            "status": "done",
            "source": read.source,
            "tracks": count,
            "history": history,
        }
        notify(
            "collection_read",
            {"label": source.collection_label, "source": read.source, "tracks": count},
        )
    complete = not failed and set(enabled) <= {source.instance_id for source in sources}
    with db.connect() as conn:
        db.owned.keep_only(conn, enabled if complete else [*enabled, LEGACY])
        owned = db.owned.apply(conn, [*enabled, LEGACY])
    if failed:
        reasons = "; ".join(f"{label}: {error}" for label, error in failed.items())
        raise CollectionSyncError(f"Could not read {reasons}. Other collections were saved.")
    return {"collections": results, "owned_tracks": owned}
