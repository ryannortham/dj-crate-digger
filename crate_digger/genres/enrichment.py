"""Budgeted provider metadata and a durable, deduplicated whole-library manifest."""

from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from typing import Any, TypedDict

from crate_digger.app.progress import stage
from crate_digger.db.identity import TrackIdentity
from crate_digger.genres import retries, selection
from crate_digger.genres.engine import GenreModel, classify
from crate_digger.genres.learning import grow
from crate_digger.genres.models import serial
from crate_digger.providers import links
from crate_digger.providers.provider import (
    GenreProvider,
    LookupBudget,
    LookupDeferred,
    LookupUnavailable,
)
from crate_digger.text.timeutil import now, parse


class Counts(TypedDict):
    matched: int
    missed: int
    failed: int
    deferred: int
    unavailable: int
    skipped: int
    skipped_below_threshold: int
    outcomes: list[dict[str, Any]]


def collect(services, provider, track_ids, budget, force=False, *, visible=False):
    counts: Counts = dict(
        matched=0,
        missed=0,
        failed=0,
        deferred=0,
        unavailable=0,
        skipped=0,
        skipped_below_threshold=0,
        outcomes=[],
    )
    if not isinstance(provider, GenreProvider):
        return counts
    requested = list(dict.fromkeys(track_ids))
    select = selection.untagged_ids if visible else selection.recommended_ids
    track_ids = select(services, requested) if requested else []
    counts["skipped_below_threshold"] = len(requested) - len(track_ids)
    if not track_ids:
        return counts
    db, repo = services.db, services.db.genres
    with db.read() as conn:
        identity = TrackIdentity.load(conn)
        known = db.links.for_provider(conn, provider.name)
        jobs = []
        for tid in dict.fromkeys(identity.representative[t] for t in track_ids):
            member = next(
                (
                    t
                    for t in identity.members(tid)
                    if t in known and known[t].external_id and repo.accepted(conn, t, provider.name)
                ),
                None,
            )
            if member is None:
                continue
            external_id = known[member].external_id
            observations = repo.observations(conn, identity.members(tid), {provider.name})
            attempt = conn.execute(
                "SELECT * FROM genre_attempts WHERE track_id=? AND provider=?",
                (member, provider.name),
            ).fetchone()
            wait = (
                720
                if attempt and attempt["outcome"] == "unavailable"
                else (
                    provider.config.error_cooldown_hours
                    if attempt and attempt["outcome"] == "failed"
                    else 24
                )
            )
            checked = parse(attempt["checked_at"]) if attempt else None
            if not force and any(row["terms"] for row in observations):
                counts["skipped"] += 1
                continue
            if not force and checked and checked + timedelta(hours=wait) > datetime.now(UTC):
                if attempt["outcome"] == "failed":
                    counts["deferred"] += 1
                    counts["outcomes"].append({"track_id": member, "outcome": "deferred"})
                else:
                    counts["skipped"] += 1
                continue
            jobs.append((member, external_id))
    for index, (tid, external_id) in enumerate(jobs):
        try:
            terms = provider.track_genres(external_id, budget)
        except LookupDeferred:
            counts["deferred"] += len(jobs) - index
            counts["outcomes"].extend(
                {"track_id": item[0], "outcome": "deferred"} for item in jobs[index:]
            )
            break
        except LookupUnavailable as exc:
            counts["unavailable"] += 1
            counts["outcomes"].append({"track_id": tid, "outcome": "unavailable"})
            with db.connect() as conn:
                repo.attempt(conn, tid, provider.name, "unavailable", str(exc))
            continue
        except Exception as exc:
            counts["failed"] += 1
            counts["outcomes"].append({"track_id": tid, "outcome": "failed"})
            with db.connect() as conn:
                repo.attempt(conn, tid, provider.name, "failed", f"{type(exc).__name__}: {exc}")
            continue
        with db.connect() as conn:
            if repo.observe(
                conn,
                tid,
                provider.name,
                external_id,
                [asdict(t) for t in terms],
                provider.genre_priority,
            ):
                outcome = "matched" if terms else "missed"
                counts[outcome] += 1
                counts["outcomes"].append({"track_id": tid, "outcome": outcome})
                repo.attempt(conn, tid, provider.name, outcome)
    return counts


def categorise(services, track_ids, progress=None, *, visible=False):
    with services.db.read() as conn:
        policy = services.db.genres.policy(conn)
    requested = list(dict.fromkeys(track_ids))
    select = selection.untagged_ids if visible else selection.recommended_ids
    track_ids = select(services, requested) if policy.enabled and requested else []
    skipped = len(requested) - len(track_ids)
    if not policy.enabled or not track_ids:
        return {
            "recordings": 0,
            "assigned": 0,
            "pending": 0,
            "skipped_below_threshold": skipped,
            "disabled": not policy.enabled,
        }
    model = (
        GenreModel(services, policy.model_questions, visible=True)
        if visible
        else GenreModel(services, policy.model_questions)
    )
    with stage(progress, "genres", "Categorise track genres") as current:
        growth = {"admitted": 0, "aliases": 0} if visible else grow(services, model)
        result = classify(services, track_ids, model, current)
        usage = model.report()
        track_usage = usage["tracks"]
        current.update(
            done=result["recordings"],
            total=result["recordings"],
            unit="recordings",
            assigned=result["assigned"],
            pending=result["pending"],
            withheld=result["withheld"],
            resolved_locally=result["resolved_locally"],
            model_cached=track_usage["cached"],
            model_fresh=track_usage["questions"] - track_usage["failed"],
            model_failed=track_usage["failed"],
            warning=f"{track_usage['failed']} track genre questions failed"
            if track_usage["failed"]
            else "",
        )
    return result | {
        "vocabulary": growth,
        "model": usage,
        "skipped_below_threshold": skipped,
    }


def manifest(services, restart=False, recommended=None):
    recommended = selection.recommended_ids(services) if recommended is None else recommended
    with services.db.connect() as conn:
        saved = conn.execute("SELECT id FROM genre_backfills ORDER BY id DESC LIMIT 1").fetchone()
        if saved and not restart:
            return saved[0]
        cursor = conn.execute(
            "INSERT INTO genre_backfills(created_at,scope) VALUES (?,?)",
            (now(), serial(recommended)),
        )
        manifest_id = cursor.lastrowid
        conn.executemany(
            "INSERT INTO genre_backfill_items(manifest_id,track_id) VALUES (?,?)",
            [(manifest_id, tid) for tid in recommended],
        )
    return manifest_id


def enrich(
    services, track_ids=None, limit=200, restart=False, force=False, progress=None, *, visible=False
):
    if type(limit) is not int or not 1 <= limit <= 2000:
        raise ValueError("Choose 1–2000 recordings per pass")
    if visible and (not track_ids or len(track_ids) > 50 or restart or force):
        raise ValueError("Visible enrichment requires 1–50 track IDs without restart or force")
    db = services.db
    with db.read() as conn:
        if not db.genres.policy(conn).enabled:
            return {"status": "done", "disabled": True}
    manifest_id = None
    skipped = 0
    if track_ids is None:
        recommended = selection.recommended_ids(services)
        manifest_id = manifest(services, restart, recommended)
        with db.connect() as conn:
            due = retries.due_ids(conn)
            conn.execute(
                "UPDATE genre_backfill_items SET state='pending' WHERE manifest_id=? AND state='withheld' AND (track_id IN (SELECT value FROM json_each(?)) OR track_id NOT IN (SELECT track_id FROM genre_inference_retries))",
                (manifest_id, serial(due)),
            )
            conn.execute(
                "UPDATE genre_backfill_items SET state='below_threshold',updated_at=? WHERE manifest_id=? AND state IN ('pending','withheld') AND track_id NOT IN (SELECT value FROM json_each(?))",
                (now(), manifest_id, serial(recommended)),
            )
            conn.execute(
                "UPDATE genre_backfill_items SET state='pending' WHERE manifest_id=? AND state='below_threshold' AND track_id IN (SELECT value FROM json_each(?))",
                (manifest_id, serial(recommended)),
            )
            skipped = conn.execute(
                "SELECT count(*) FROM genre_backfill_items WHERE manifest_id=? AND state='below_threshold'",
                (manifest_id,),
            ).fetchone()[0]
            scope = conn.execute(
                "SELECT scope FROM genre_backfills WHERE id=?", (manifest_id,)
            ).fetchone()[0]
            track_ids = [
                r[0]
                for r in conn.execute(
                    "SELECT i.track_id FROM json_each(?) s JOIN genre_backfill_items i ON i.track_id=s.value AND i.manifest_id=? WHERE i.state='pending' ORDER BY i.updated_at IS NOT NULL, i.updated_at, CAST(s.key AS INTEGER) LIMIT ?",
                    (scope, manifest_id, limit),
                )
            ]
    else:
        if (
            not track_ids
            or len(track_ids) > 2000
            or any(type(t) is not int or t <= 0 for t in track_ids)
        ):
            raise ValueError("Supply 1–2000 positive track IDs")
        with db.read() as conn:
            identity = TrackIdentity.load(conn)
            if any(t not in identity.representative for t in track_ids):
                raise KeyError("Track not found")
        requested = list(dict.fromkeys(track_ids))
        select = selection.untagged_ids if visible else selection.recommended_ids
        track_ids = select(services, requested)
        skipped = len(requested) - len(track_ids)
        track_ids = track_ids[:limit]
    if not track_ids:
        return {
            "recordings": 0,
            "assigned": 0,
            "pending": 0,
            "skipped_below_threshold": skipped,
            "providers": {},
            "manifest_id": manifest_id,
            "remaining": 0,
            "status": "done",
        }
    providers: dict[str, dict[str, Any]] = {}
    for provider in services.providers():
        budget = LookupBudget(
            provider.config.lookup_budget
            if provider.config.lookup_budget is not None
            else services.config.enrichment.lookup_budget
        )
        with db.read() as conn:
            duos = db.tracks.preserved(conn)
            identity = TrackIdentity.load(conn)
            unmatched = [
                tid
                for tid in track_ids
                if not any(
                    db.genres.accepted(conn, t, provider.name) for t in identity.members(tid)
                )
            ]
        matched = links.match(
            db,
            provider,
            unmatched,
            force,
            duos,
            progress,
            budget=budget,
            artwork=False,
            missing_only=True,
        )
        with db.read() as conn:
            reported = {o["track_id"] for o in matched["outcomes"]}
            for tid in unmatched:
                if tid in reported:
                    continue
                attempt = conn.execute(
                    "SELECT outcome FROM link_attempts WHERE provider=? AND track_id IN (SELECT value FROM json_each(?)) ORDER BY attempted_at DESC LIMIT 1",
                    (provider.name, serial(identity.members(tid))),
                ).fetchone()
                if attempt and attempt[0] == "failed":
                    matched["deferred"] += 1
                    matched["outcomes"].append({"track_id": tid, "outcome": "deferred"})
        genres = collect(services, provider, track_ids, budget, force, visible=visible)
        providers[provider.name] = {
            "links": matched,
            "genres": genres,
            "used": budget.used,
            "budget": budget.limit,
        }
    result = categorise(services, track_ids, progress, visible=visible)
    with db.connect() as conn:
        identity = TrackIdentity.load(conn)
        incomplete = any(
            p["genres"]["deferred"]
            or p["genres"]["failed"]
            or p["links"].get("deferred")
            or p["links"].get("failed")
            for p in providers.values()
        )
        blocked = {
            identity.representative[item["track_id"]]
            for p in providers.values()
            for section in ("links", "genres")
            for item in p[section].get("outcomes", [])
            if item["outcome"] in ("failed", "deferred")
        }
        blocked.update(result.get("deferred_track_ids", []))
        withheld = set(result.get("withheld_track_ids", []))
        pending = set()
        for tid in track_ids:
            assigned = db.genres.assignment(conn, identity.members(tid))
            representative = identity.representative[tid]
            complete = (assigned or representative in withheld) and representative not in blocked
            if not complete:
                pending.add(identity.representative[tid])
            if manifest_id:
                conn.execute(
                    "UPDATE genre_backfill_items SET state=?,updated_at=? WHERE manifest_id=? AND track_id=?",
                    (
                        "withheld"
                        if complete and representative in withheld
                        else "done"
                        if complete
                        else "pending",
                        now(),
                        manifest_id,
                        tid,
                    ),
                )
        remaining = (
            conn.execute(
                "SELECT count(*) FROM genre_backfill_items WHERE manifest_id=? AND state='pending'",
                (manifest_id,),
            ).fetchone()[0]
            if manifest_id
            else len(pending)
        )
    return result | {
        "providers": providers,
        "manifest_id": manifest_id,
        "skipped_below_threshold": skipped,
        "remaining": remaining,
        "status": "partial"
        if incomplete or pending or result.get("model", {}).get("failed")
        else "done",
    }
