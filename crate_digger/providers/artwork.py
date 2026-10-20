"""Bounded optional enrichment inside the caller's run; reads remain cache-only."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from time import monotonic

from crate_digger.providers import links
from crate_digger.providers.provider import ArtworkProvider, LookupBudget, LookupDeferred
from crate_digger.ranking.corpus import Corpus
from crate_digger.text.normalise import clean_token
from crate_digger.text.timeutil import now, parse


def people(db, provider, person_ids, budget, force=False, progress=None, track_ids=()):
    counts = dict(matched=0, missed=0, failed=0, deferred=0, skipped=0)
    outcomes = []
    with db.connect() as conn:
        names = {r["id"]: r["name"] for r in conn.execute("SELECT id, name FROM people")}
        stored = {
            r["person_id"]: dict(r)
            for r in conn.execute("SELECT * FROM person_artwork WHERE provider=?", (provider.name,))
        }
        references = {}
        selected = set(track_ids)
        for row in conn.execute(
            "SELECT track_id, external_id, evidence FROM track_links "
            "WHERE provider=? AND external_id IS NOT NULL",
            (provider.name,),
        ):
            if row["track_id"] not in selected:
                continue
            evidence = json.loads(row["evidence"] or "{}")
            if evidence.get("method") != "search":
                continue
            for name in evidence.get("candidate", {}).get("artists", []):
                references.setdefault(clean_token(name), []).append(row["external_id"])
    for pid in dict.fromkeys(person_ids):
        if pid not in names:
            continue
        old = stored.get(pid)
        if old and not force:
            checked = parse(old["checked_at"])
            wait = (
                timedelta(hours=provider.config.error_cooldown_hours)
                if old["outcome"] == "failed"
                else timedelta(days=provider.config.search_cooldown_days)
            )
            if old["outcome"] == "matched":
                wait = timedelta(days=30)
            if checked and checked + wait > datetime.now(UTC):
                counts["skipped"] += 1
                continue
        image, error = None, None
        try:
            matched_tracks = list(dict.fromkeys(references.get(clean_token(names[pid]), [])))
            image = (
                provider.person_artwork_from_tracks(names[pid], matched_tracks, budget)
                if matched_tracks
                else provider.person_artwork(names[pid], budget)
            )
            outcome = "matched" if image else "missed"
        except LookupDeferred:
            counts["deferred"] += 1
            continue
        except Exception as exc:
            outcome, error = "failed", f"{type(exc).__name__}: {exc}"
        counts[outcome] += 1
        with db.connect() as conn:
            conn.execute(
                """INSERT INTO person_artwork VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(person_id, provider) DO UPDATE SET
                external_id=CASE WHEN excluded.outcome='failed' THEN person_artwork.external_id ELSE excluded.external_id END,
                matched_name=CASE WHEN excluded.outcome='failed' THEN person_artwork.matched_name ELSE excluded.matched_name END,
                url=CASE WHEN excluded.outcome='failed' THEN person_artwork.url ELSE excluded.url END,
                outcome=excluded.outcome, error=excluded.error, checked_at=excluded.checked_at""",
                (
                    pid,
                    provider.name,
                    image.external_id if image else None,
                    image.name if image else None,
                    image.url if image else None,
                    outcome,
                    error,
                    now(),
                ),
            )
        outcomes.append({"person_id": pid, "outcome": outcome, "error": error})
        if progress:
            progress(
                "person_artwork",
                {
                    "label": provider.label,
                    "name": names[pid],
                    "outcome": outcome,
                    "error": error or "",
                },
            )
    return counts | {"outcomes": outcomes}


def backfill_ids(services, track_ids, conn):
    extra = [
        r[0]
        for r in conn.execute(
            "SELECT ci.track_id FROM crate_tracks ci JOIN crates c ON c.id=ci.crate_id "
            "WHERE c.id IN (SELECT MAX(id) FROM crates GROUP BY kind) ORDER BY c.id DESC, ci.position"
        )
    ]
    linked = services.db.links.matched(conn)
    reviewed = [
        r[0]
        for r in conn.execute("SELECT track_id FROM reviews ORDER BY reviewed_at DESC")
        if r[0] in linked
    ]
    return list(dict.fromkeys([*track_ids, *extra, *reviewed]))


def match_visible_tracks(services, provider, track_ids, budget, force=False, progress=None):
    """Keep a third of the request budget available for people photos."""
    remaining = budget.limit - budget.used
    reserve = remaining // 3 if isinstance(provider, ArtworkProvider) else 0
    track_budget = LookupBudget(remaining - reserve)
    try:
        return links.match(
            services.db,
            provider,
            track_ids,
            force,
            services.config.library.preserved_duos,
            progress,
            budget=track_budget,
            artwork=True,
        )
    finally:
        budget.take(track_budget.used)


def enrich(
    services,
    track_ids,
    progress=None,
    *,
    providers=None,
    budget=None,
    match_tracks=True,
    force=False,
    backfill=False,
    person_ids=(),
):
    """Match exact ordered IDs first, then their people and preferences, within one budget."""
    started = monotonic()
    budget = (
        budget if budget is not None else LookupBudget(services.config.enrichment.lookup_budget)
    )
    providers = providers if providers is not None else services.providers()
    results = {}
    with services.db.connect() as conn:
        corpus = Corpus(conn, services.db.settings.taste(conn))
        if backfill:
            track_ids = backfill_ids(services, track_ids, conn)
        person_ids = list(person_ids)
        for tid in track_ids:
            person_ids.extend(p for p, _ in corpus.credits.get(tid, []))
            person_ids.extend(
                p for sid in corpus.counted(tid) for p in corpus.curators.get(sid, [])
            )
        person_ids.extend(p for prefs in corpus.prefs.values() for p in prefs)
    for provider in providers:
        if not isinstance(provider, ArtworkProvider):
            continue
        tracks = (
            match_visible_tracks(services, provider, track_ids, budget, force, progress)
            if match_tracks
            else {}
        )
        photos = people(services.db, provider, person_ids, budget, force, progress, track_ids)
        results[provider.name] = {"tracks": tracks, "people": photos}
    report = {
        "providers": results,
        "budget": budget.limit,
        "used": budget.used,
        "seconds": round(monotonic() - started, 2),
    }
    report["failed"] = sum(
        r["tracks"].get("failed", 0) + r["people"]["failed"] for r in results.values()
    )
    report["deferred"] = sum(
        r["tracks"].get("deferred", 0) + r["people"]["deferred"] for r in results.values()
    )
    if progress and match_tracks:
        progress("artwork_enriched", report)
    return report


def optional(services, track_ids, progress=None, *, next_dig=False):
    """A saved crate survives even an unexpected optional enrichment failure."""
    try:
        person_ids = []
        if next_dig:
            plan = services.tracklists_fetch(dry_run=True)
            person_ids = [
                p["person_id"]
                for source in plan.get("sources", {}).values()
                for p in source.get("plan", [])[: source.get("stop_after", 10)]
                if p.get("person_id") is not None
            ]
        return enrich(services, track_ids, progress, backfill=True, person_ids=person_ids)
    except Exception as error:
        report = {
            "failed": 1,
            "deferred": len(track_ids),
            "error": f"{type(error).__name__}: {error}",
        }
        if progress:
            progress("artwork_failed", report)
        return report
