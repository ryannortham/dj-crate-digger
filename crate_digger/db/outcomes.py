"""Prospective observations only. Nothing here supplies labels or ranking features."""

from __future__ import annotations

import json
import sqlite3
from contextvars import ContextVar
from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

from crate_digger.db.identity import TrackIdentity
from crate_digger.text.timeutil import now

CURRENT_RUN: ContextVar[int | None] = ContextVar("outcome_run", default=None)
ATTRIBUTION_DAYS = 90


def discover(conn: sqlite3.Connection, tracklist_id: int) -> None:
    identity = TrackIdentity.load(conn)
    for row in conn.execute(
        "SELECT DISTINCT track_id FROM tracklist_tracks WHERE tracklist_id = ?", (tracklist_id,)
    ):
        t = row[0]
        conn.execute(
            "INSERT OR IGNORE INTO discovery_observations VALUES (?, ?, ?, ?, ?, ?)",
            (
                t,
                tracklist_id,
                now(),
                t not in identity.owned,
                json.dumps(identity.describe(t)),
                CURRENT_RUN.get(),
            ),
        )


def configure_collections(conn: sqlite3.Connection, enabled: list[str]) -> None:
    for row in conn.execute("SELECT collection FROM collection_observation_state"):
        if row[0] not in enabled:
            conn.execute(
                "UPDATE collection_observation_state SET active = 0 WHERE collection = ?", (row[0],)
            )


def observe_collection(conn: sqlite3.Connection, collection: str, copies: dict) -> None:
    """Called atomically with a successful collection replacement, before ownership changes."""
    stamp = now()
    state = conn.execute(
        "SELECT * FROM collection_observation_state WHERE collection = ?", (collection,)
    ).fetchone()
    baseline = state is None or not state["active"]
    identity = TrackIdentity.load(conn)
    ambiguous = {t for group in identity.ambiguous for t in group}
    for t, copy in copies.items():
        members = identity.members(t)
        discoveries = list(
            conn.execute(
                f"SELECT * FROM discovery_observations WHERE track_id IN ({','.join('?' * len(members))}) "  # noqa: S608 - Internal SQL identifiers and placeholders; values are bound separately.
                "ORDER BY observed_at, track_id",
                members,
            )
        )
        first = discoveries[0] if discoveries else None
        previous = conn.execute(
            f"SELECT 1 FROM collection_outcomes WHERE track_id IN ({','.join('?' * len(members))})",  # noqa: S608 - Internal SQL identifiers and placeholders; values are bound separately.
            members,
        ).fetchone()
        raw_dates = [
            d
            for member in members
            if member in copies
            for d in copies[member].get("observation_dates", [copies[member].get("date_added")])
        ]
        dated = []
        for raw in raw_dates:
            try:
                parsed = datetime.fromisoformat(str(raw))
                if "T" in str(raw) or " " in str(raw):
                    if parsed.tzinfo is None:
                        continue
                else:
                    parsed = parsed.replace(tzinfo=UTC)
                dated.append((parsed, raw))
            except ValueError:
                pass
        raw_date = min(dated, key=lambda v: v[0])[1] if dated else copy.get("date_added")
        classification = "unknown_date"
        if baseline:
            classification = "baseline"
        elif previous or t in identity.owned:
            classification = "previously_owned"
        elif t in ambiguous:
            classification = "ambiguous_identity"
        elif first is None or not first["unowned"]:
            classification = "no_unowned_discovery"
        else:
            try:
                if "T" in str(raw_date) or " " in str(raw_date):
                    added_at = datetime.fromisoformat(str(raw_date))
                    if added_at.tzinfo is None:
                        classification = "unknown_timezone"
                    else:
                        discovered_at = datetime.fromisoformat(first["observed_at"])
                        observed_at = datetime.fromisoformat(stamp)
                        classification = (
                            "predates_discovery"
                            if added_at <= discovered_at
                            else "future_date"
                            if added_at > observed_at
                            else "observed_adoption"
                        )
                else:
                    added = date.fromisoformat(str(raw_date))
                    discovered = date.fromisoformat(first["observed_at"][:10])
                    # Day-level dates cannot order events on the same day.
                    classification = (
                        "predates_discovery"
                        if added < discovered
                        else "same_day_unknown"
                        if added == discovered
                        else "future_date"
                        if added > date.fromisoformat(stamp[:10])
                        else "observed_adoption"
                    )
            except ValueError:
                pass
        if classification == "observed_adoption" and len(dated) != len(raw_dates):
            classification = "uncertain_copy_dates"
        conn.execute(
            "INSERT OR IGNORE INTO collection_outcomes "
            "(track_id, collection, observed_at, collection_date, classification, "
            "discovery_track_id, identity, run_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                t,
                collection,
                stamp,
                raw_date,
                classification,
                first["track_id"] if first else None,
                json.dumps(identity.describe(t) | {"collection_dates": raw_dates}),
                CURRENT_RUN.get(),
            ),
        )
    conn.execute(
        "INSERT INTO collection_observation_state VALUES (?, 1, ?, ?) "
        "ON CONFLICT(collection) DO UPDATE SET active = 1, baseline_at = excluded.baseline_at, "
        "checked_at = excluded.checked_at",
        (collection, stamp if baseline else state["baseline_at"], stamp),
    )


def successful(conn, corpus, track_id: int, basis_key: str, basis: dict) -> None:
    """Freeze first counted set per source and exact basis, even if later owned or cleared."""
    if any(track_id in group for group in corpus.identity.ambiguous):
        return
    if track_id in {c["track_id"] for c in corpus.review_conflicts}:
        return
    members = corpus.identity.members(track_id)
    first = conn.execute(
        f"SELECT unowned FROM discovery_observations WHERE track_id IN ({','.join('?' * len(members))}) "  # noqa: S608 - Internal SQL identifiers and placeholders; values are bound separately.
        "ORDER BY observed_at, track_id LIMIT 1",
        members,
    ).fetchone()
    if first is None or not first[0]:
        return
    sources = {}
    for s in sorted(corpus.counted_sets(track_id)):
        sources.setdefault(corpus.tracklists[s]["source"], s)
    for source, s in sources.items():
        conn.execute(
            "INSERT OR IGNORE INTO successful_finds "
            "(track_id, tracklist_id, source, observed_at, basis_key, basis, identity, run_id) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                track_id,
                s,
                source,
                now(),
                basis_key,
                json.dumps(basis | {"source_tracklist": corpus.tracklists[s]}, default=str),
                json.dumps(corpus.identity.describe(track_id)),
                CURRENT_RUN.get(),
            ),
        )


def presentation(
    conn,
    items: list[dict],
    surface: str,
    kind: str = "regular",
    presentation_id: str | None = None,
    *,
    identity: TrackIdentity | None = None,
) -> str:
    """An adapter's delivery receipt. It makes no claim about display or listening."""
    key = presentation_id or uuid4().hex
    identity = identity or TrackIdentity.load(conn)
    conn.execute(
        "INSERT OR IGNORE INTO recommendation_presentations "
        "(id, surface, kind, run_id, created_at) VALUES (?, ?, ?, ?, ?)",
        (key, surface, kind, CURRENT_RUN.get(), now()),
    )
    for item in items:
        t = item["track_id"]
        conn.execute(
            "INSERT OR IGNORE INTO recommendation_exposures VALUES (?, ?, 'delivered', ?, ?, ?)",
            (
                key,
                t,
                now(),
                ("exploration" if item.get("exploration") else "top")
                if kind == "regular"
                else None,
                json.dumps(identity.describe(t)),
            ),
        )
    return key


def display(conn, presentation_id: str, track_ids: list[int]) -> dict:
    if not track_ids or len(track_ids) > 500:
        raise ValueError("Provide between 1 and 500 displayed track IDs")
    row = conn.execute(
        "SELECT surface FROM recommendation_presentations WHERE id = ?", (presentation_id,)
    ).fetchone()
    if row is None:
        raise KeyError("No presentation with that ID")
    if row[0] != "web":
        raise ValueError("Only the web interface can observe visible display")
    for t in set(track_ids):
        found = conn.execute(
            "SELECT * FROM recommendation_exposures WHERE presentation_id = ? "
            "AND track_id = ? AND stage = 'delivered'",
            (presentation_id, t),
        ).fetchone()
        if found is None:
            raise ValueError(f"Track {t} was not delivered in this presentation")
        conn.execute(
            "INSERT OR IGNORE INTO recommendation_exposures VALUES (?, ?, 'displayed', ?, ?, ?)",
            (presentation_id, t, now(), found["queue_slot"], found["identity"]),
        )
    return {"presentation_id": presentation_id, "displayed": len(set(track_ids))}


def adoption_conflicts(conn, identity) -> set[int]:
    """Later copies can reveal pre-existing ownership; retain observations, flag qualification."""
    conflicts = set()
    for row in conn.execute(
        "SELECT c.track_id, c.collection_date, d.observed_at FROM collection_outcomes c "
        "JOIN discovery_observations d ON d.track_id = c.discovery_track_id"
    ):
        raw = row["collection_date"]
        try:
            if "T" in str(raw) or " " in str(raw):
                added = datetime.fromisoformat(raw)
                before = added.tzinfo is not None and added <= datetime.fromisoformat(
                    row["observed_at"]
                )
            else:
                before = date.fromisoformat(raw) < date.fromisoformat(row["observed_at"][:10])
        except (TypeError, ValueError):
            before = False
        if before:
            conflicts.add(identity.representative[row["track_id"]])
    return conflicts


_HISTORY_REFS = """
    SELECT rowid AS ref, track_id, observed_at, 'discovery' AS event FROM discovery_observations
    UNION ALL SELECT rowid, track_id, observed_at, 'collection' FROM collection_outcomes
    UNION ALL SELECT rowid, track_id, observed_at, 'successful_find' FROM successful_finds
    UNION ALL SELECT rowid, track_id, reviewed_at, 'review' FROM review_history
    UNION ALL SELECT rowid, track_id, observed_at, stage FROM recommendation_exposures
"""
_HISTORY_DETAIL = {
    "discovery": "SELECT * FROM discovery_observations WHERE rowid=?",
    "collection": "SELECT * FROM collection_outcomes WHERE rowid=?",
    "successful_find": "SELECT * FROM successful_finds WHERE rowid=?",
    "review": "SELECT * FROM review_history WHERE rowid=?",
}


def history(conn, identity, track_id, limit, offset) -> dict:
    if track_id is not None and track_id not in identity.tracks:
        raise KeyError(f"No track {track_id}")
    # Sort narrow event references first. Decode identity, basis and exposure evidence
    # only for the page being returned.
    source = f" FROM ({_HISTORY_REFS})"
    params = ()
    if track_id is not None:
        source += " WHERE track_id IN (SELECT value FROM json_each(?))"
        params = (json.dumps(identity.members(track_id)),)
    total = conn.execute("SELECT count(*)" + source, params).fetchone()[0]
    refs = conn.execute(
        "SELECT ref,event"
        + source
        + " ORDER BY observed_at DESC,track_id DESC,event DESC,ref LIMIT ? OFFSET ?",
        (*params, limit, offset),
    )
    labels, conflicts = identity.reviews(conn.execute("SELECT * FROM reviews"))
    conflict_ids = {c["track_id"] for c in conflicts}
    collection_conflicts = adoption_conflicts(conn, identity)
    result = []
    for ref, event in refs:
        if event in ("delivered", "displayed"):
            row = conn.execute(
                "SELECT e.*,p.surface,p.kind,p.run_id FROM recommendation_exposures e "
                "JOIN recommendation_presentations p ON p.id=e.presentation_id WHERE e.rowid=?",
                (ref,),
            ).fetchone()
            result.append(dict(row) | {"event": event, "identity": json.loads(row["identity"])})
            continue
        row = conn.execute(_HISTORY_DETAIL[event], (ref,)).fetchone()
        item = dict(row)
        item["event"] = event
        item["observed_at"] = item.get("observed_at", item.get("reviewed_at"))
        for field in ("identity", "basis"):
            if field in item:
                item[field] = json.loads(item[field])
        item["current_identity"] = identity.describe(row["track_id"])
        representative = identity.representative[row["track_id"]]
        item["current_review"] = labels.get(representative)
        item["review_conflict"] = representative in conflict_ids
        if event == "collection":
            item["current_adoption_status"] = (
                "contradicted_by_collection_date"
                if representative in collection_conflicts
                and item["classification"] == "observed_adoption"
                else item["classification"]
            )
        if event == "successful_find":
            item["basis_status"] = "frozen_exact_assessment"
            if item["basis"]["type"] == "review":
                latest = conn.execute(
                    f"SELECT id FROM review_history WHERE track_id IN ({','.join('?' * len(identity.members(row['track_id'])))}) "  # noqa: S608 - Internal SQL identifiers and placeholders; values are bound separately.
                    "ORDER BY id DESC LIMIT 1",
                    identity.members(row["track_id"]),
                ).fetchone()
                item["basis_status"] = (
                    "current_review"
                    if latest and latest[0] == item["basis"]["review_id"]
                    else "superseded_review"
                )
        result.append(item)
    return {"items": result, "total": total, "limit": limit, "offset": offset}


def metrics(conn) -> dict:
    """Descriptive cohorts, logical recordings counted once within each cohort."""
    identity = TrackIdentity.load(conn)
    labels, conflicts = identity.reviews(conn.execute("SELECT * FROM reviews"))
    rep = identity.representative
    ambiguous = {rep[t] for group in identity.ambiguous for t in group}
    collection_conflicts = adoption_conflicts(conn, identity)
    adoptions = {
        rep[r["track_id"]]: dict(r)
        for r in conn.execute(
            "SELECT * FROM collection_outcomes WHERE classification = 'observed_adoption' "
            "ORDER BY observed_at DESC, id DESC"
        )
        if rep[r["track_id"]] not in ambiguous | collection_conflicts
    }
    outcomes = [dict(r) for r in conn.execute("SELECT * FROM collection_outcomes")]
    states = list(conn.execute("SELECT * FROM collection_observation_state"))
    uncertain = {rep[r["track_id"]] for r in outcomes if r["classification"] != "observed_adoption"}
    uncertain -= adoptions.keys()
    uncertain |= collection_conflicts
    cohorts = {}
    exposure_rows = [
        dict(r)
        for r in conn.execute(
            "SELECT e.*, p.kind, p.surface FROM recommendation_exposures e "
            "JOIN recommendation_presentations p ON p.id = e.presentation_id"
        )
    ]
    for row in exposure_rows:
        keys = (
            "all",
            f"stage:{row['stage']}",
            f"kind:{row['kind']}:{row['stage']}",
            f"slot:{row['queue_slot'] or 'requested'}:{row['stage']}",
            f"surface:{row['surface']}:{row['stage']}",
        )
        for key in keys:
            tracks = cohorts.setdefault(key, {})
            t = rep[row["track_id"]]
            tracks[t] = min(tracks.get(t, row["observed_at"]), row["observed_at"])
    result = {}
    today = date.fromisoformat(now()[:10])
    for key, tracks in cohorts.items():
        reviewed = [labels[t] for t in tracks if t in labels]
        adopted, mature = 0, 0
        for t, stamp in tracks.items():
            start = date.fromisoformat(stamp[:10])
            end = start + timedelta(days=ATTRIBUTION_DAYS)
            followed = states and all(
                s["active"]
                and s["baseline_at"][:10] <= start.isoformat()
                and s["checked_at"][:10] > end.isoformat()
                for s in states
            )
            if today > end and followed and t not in ambiguous and t not in uncertain:
                mature += 1
                adoption = adoptions.get(t)
                if adoption:
                    raw = adoption["collection_date"]
                    day = date.fromisoformat(raw[:10])
                    after = (
                        datetime.fromisoformat(raw) > datetime.fromisoformat(stamp)
                        if "T" in raw or " " in raw
                        else day > start
                    )
                    if after and day <= end:
                        adopted += 1
        result[key] = {
            "logical_tracks": len(tracks),
            "reviewed": len(reviewed),
            "unknown": len(tracks) - len(reviewed),
            "up": reviewed.count("up"),
            "down": reviewed.count("down"),
            "dismiss": reviewed.count("dismiss"),
            "up_rate_reviewed": round(reviewed.count("up") / len(reviewed), 3)
            if reviewed
            else None,
            "mature_90_day_tracks": mature,
            "adopted_within_90_days": adopted,
            "adoption_unknown": sum(t in uncertain or t in ambiguous for t in tracks),
            "adoption_rate_90_days": round(adopted / mature, 3) if mature else None,
        }
    return {
        "attribution_days": ATTRIBUTION_DAYS,
        "cohorts": result,
        "observed_adoptions": len(adoptions),
        "review_conflicts": conflicts,
        "collection_chronology_conflicts": sorted(collection_conflicts),
        "collection_classifications": {
            c: sum(r["classification"] == c for r in outcomes)
            for c in sorted({r["classification"] for r in outcomes})
        },
        "note": "Descriptive chronology, not causal attribution; unknowns are not dislikes.",
    }
