"""Bounded optional enrichment inside the caller's run; reads remain cache-only."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from time import monotonic

from crate_digger.providers import biographies, covers, links
from crate_digger.providers.lookups import lookups
from crate_digger.providers.provider import (
    ArtworkProvider,
    BiographyProvider,
    LookupBudget,
    LookupDeferred,
)
from crate_digger.ranking.corpus import Corpus
from crate_digger.text.normalise import clean_token
from crate_digger.text.timeutil import now, parse


def people(
    db,
    provider,
    person_ids,
    budget,
    force=False,
    progress=None,
    track_ids=(),
    *,
    missing_only=False,
):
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
    due = []
    for pid in dict.fromkeys(person_ids):
        if pid not in names:
            continue
        if person_due(stored.get(pid), provider.config, force=force, missing_only=missing_only):
            due.append(pid)
        else:
            counts["skipped"] += 1

    def lookup(pid):
        matched_tracks = list(dict.fromkeys(references.get(clean_token(names[pid]), [])))
        return (
            provider.person_artwork_from_tracks(names[pid], matched_tracks, budget)
            if matched_tracks
            else provider.person_artwork(names[pid], budget)
        )

    for pid, result in lookups(provider, due, lookup):
        image, error = None, None
        try:
            image = result.result()
            outcome = "matched" if image and image.url else "missed"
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
    linked = services.db.links.matched(conn)
    reviewed = [
        r[0]
        for r in conn.execute("SELECT track_id FROM reviews ORDER BY reviewed_at DESC")
        if r[0] in linked
    ]
    return list(dict.fromkeys([*track_ids, *reviewed]))


def match_visible_tracks(
    services, provider, track_ids, budget, force=False, progress=None, *, missing_only=False
):
    """Keep a third of the request budget available for people photos."""
    remaining = budget.limit - budget.used
    reserve = remaining // 3 if isinstance(provider, ArtworkProvider) else 0
    track_budget = LookupBudget(remaining - reserve)
    with services.db.read() as conn:
        duos = services.db.tracks.preserved(conn)
    try:
        return links.match(
            services.db,
            provider,
            track_ids,
            force,
            duos,
            progress,
            budget=track_budget,
            artwork=True,
            missing_only=missing_only,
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
    missing_only=False,
):
    """Match exact ordered IDs first, then their people and preferences, within one budget."""
    started = monotonic()
    budget = (
        budget if budget is not None else LookupBudget(services.config.enrichment.lookup_budget)
    )
    providers = providers if providers is not None else services.providers()
    results = {}
    with services.db.connect() as conn:
        corpus = Corpus(
            conn,
            services.db.settings.taste(conn),
            providers={p.name: p.label for p in services.providers()},
        )
        if backfill:
            track_ids = backfill_ids(services, track_ids, conn)
        person_ids = list(person_ids)
        for tid in track_ids:
            person_ids.extend(p for p, _ in corpus.credits.get(tid, []))
            person_ids.extend(
                p for sid in corpus.counted(tid) for p in corpus.curators.get(sid, [])
            )
        if not missing_only:
            person_ids.extend(p for prefs in corpus.prefs.values() for p in prefs)
    preferred = {p.name for p in services.providers() if not p.config.fallback_only}
    for provider in sorted(providers, key=lambda p: p.config.fallback_only):
        if not isinstance(provider, ArtworkProvider):
            continue
        ids = track_ids
        cover_ids = []
        if provider.config.fallback_only:
            with services.db.connect() as conn:
                matched = services.db.links.matched(conn)
                primary_covers = {
                    row["track_id"]
                    for row in conn.execute(
                        "SELECT track_id, provider, evidence FROM track_links WHERE external_id IS NOT NULL"
                    )
                    if row["provider"] in preferred
                    and (json.loads(row["evidence"] or "{}").get("candidate", {})).get(
                        "artwork_url"
                    )
                }
            ids = [
                tid
                for tid in track_ids
                if not any(
                    set(matched.get(member, {})) & (preferred - {provider.name})
                    for member in corpus.identity.members(tid)
                )
            ]
            if getattr(provider.config, "artwork_fallback", False):
                cover_ids = [
                    tid
                    for tid in track_ids
                    if tid not in ids
                    and not any(member in primary_covers for member in corpus.identity.members(tid))
                ]

        def phase(detail, label=provider.label):
            if progress:
                progress("artwork_phase", {"label": label, "detail": detail})

        if match_tracks:
            phase(f"Checking listening links and covers for {len(ids):,} tracks")
        tracks = (
            match_visible_tracks(
                services, provider, ids, budget, force, progress, missing_only=missing_only
            )
            if match_tracks
            else {}
        )
        remaining = budget.limit - budget.used
        cover_budget = LookupBudget(remaining - remaining // 3)
        try:
            if cover_ids:
                phase(f"Finding supplementary covers for {len(cover_ids):,} tracks")
            supplementary = (
                covers.enrich(services, provider, corpus, cover_ids, cover_budget, force)
                if cover_ids
                else {}
            )
        finally:
            budget.take(cover_budget.used)
        phase(f"Checking artist photos for {len(set(person_ids)):,} people")
        photos = people(
            services.db,
            provider,
            person_ids,
            budget,
            force,
            progress,
            track_ids,
            missing_only=missing_only,
        )
        if isinstance(provider, BiographyProvider) and provider.biography_fallback:
            # Wait for every primary biography without changing listening-provider order.
            bios = dict(matched=0, missed=0, failed=0, deferred=0)
        else:
            if isinstance(provider, BiographyProvider):
                phase("Checking saved artist biographies and refreshing eligible profiles")
            bios = biographies.enrich(
                services.db, provider, person_ids, budget, force, providers=services.providers()
            )
        results[provider.name] = {
            "tracks": tracks,
            "people": photos,
            "biographies": bios,
            "covers": supplementary,
        }
    for provider in providers:
        if (
            provider.name in results
            and isinstance(provider, BiographyProvider)
            and provider.biography_fallback
        ):
            if progress:
                progress(
                    "artwork_phase",
                    {
                        "label": provider.label,
                        "detail": "Checking saved artist biographies and refreshing eligible profiles",
                    },
                )
            results[provider.name]["biographies"] = biographies.enrich(
                services.db, provider, person_ids, budget, force, providers=services.providers()
            )
    report = {
        "providers": results,
        "budget": budget.limit,
        "used": budget.used,
        "seconds": round(monotonic() - started, 2),
    }
    report["failed"] = sum(
        r["tracks"].get("failed", 0)
        + r["people"]["failed"]
        + r["biographies"]["failed"]
        + r["covers"].get("failed", 0)
        for r in results.values()
    )
    report["deferred"] = sum(
        r["tracks"].get("deferred", 0)
        + r["people"]["deferred"]
        + r["biographies"]["deferred"]
        + r["covers"].get("deferred", 0)
        for r in results.values()
    )
    report["completed"] = sum(
        r["tracks"].get("checked", 0)
        + sum(r["people"][outcome] for outcome in ("matched", "missed", "failed"))
        + sum(r["biographies"][outcome] for outcome in ("matched", "missed", "failed"))
        + sum(r["covers"].get(outcome, 0) for outcome in ("matched", "missed", "failed"))
        for r in results.values()
    )
    if progress and match_tracks:
        progress("artwork_enriched", report)
    return report


def optional(services, track_ids, progress=None, *, next_dig=False):
    """Current recommendations survive even an unexpected optional enrichment failure."""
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


def person_due(old, config, *, force=False, missing_only=False):
    if missing_only and old and old["url"]:
        return False
    if not old or force:
        return True
    checked = parse(old["checked_at"])
    wait = (
        timedelta(days=30)
        if old["outcome"] == "matched" and old["url"]
        else timedelta(hours=config.error_cooldown_hours)
        if old["outcome"] == "failed"
        else timedelta(hours=config.artwork_cooldown_hours)
    )
    return not checked or checked + wait <= datetime.now(UTC)


def pending_images(services, corpus, track_ids, person_ids):
    """Cache-only eligibility for individual images, including saved misses and errors."""
    providers = services.providers()
    preferred = {p.name for p in providers if not p.config.fallback_only}
    tracks, people_ids = set(), set()
    with services.db.read() as conn:
        duos = services.db.tracks.preserved(conn)
        matched = services.db.links.matched(conn)
        photos = {
            (r["person_id"], r["provider"]): dict(r)
            for r in conn.execute("SELECT * FROM person_artwork")
        }
    for provider in providers:
        if not isinstance(provider, ArtworkProvider):
            continue
        ids = [
            tid
            for tid in track_ids
            if not provider.config.fallback_only
            or not any(
                set(matched.get(member, {})) & (preferred - {provider.name})
                for member in corpus.identity.members(tid)
            )
        ]
        due = links.pending_artwork_ids(services.db, provider, ids, duos)
        members = {member for tid in due for member in corpus.identity.members(tid)}
        tracks.update(tid for tid in ids if tid in members)
        people_ids.update(
            pid
            for pid in person_ids
            if person_due(photos.get((pid, provider.name)), provider.config, missing_only=True)
        )
    return {"tracks": sorted(tracks), "people": sorted(people_ids)}
