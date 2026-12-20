"""Bounded optional enrichment inside the caller's run; reads remain cache-only."""

from __future__ import annotations

import json
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from time import monotonic
from typing import Any

from crate_digger.app.progress import stage
from crate_digger.providers import biographies, links, portrait_crops
from crate_digger.providers.lookups import lookups
from crate_digger.providers.provider import (
    ArtworkProvider,
    BiographyProvider,
    LookupBudget,
    LookupDeferred,
    TrackArtworkProvider,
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
        targets = {clean_token(names[pid]) for pid in person_ids if pid in names}
        rows = conn.execute(
            "SELECT track_id, external_id, evidence FROM track_links "
            "WHERE provider=? AND external_id IS NOT NULL ORDER BY track_id",
            (provider.name,),
        ).fetchall()
        # Prefer the caller's tracks, then corroborate standalone people from saved matches.
        for row in sorted(rows, key=lambda row: row["track_id"] not in selected):
            evidence = json.loads(row["evidence"] or "{}")
            if evidence.get("method") != "search":
                continue
            for name in evidence.get("candidate", {}).get("artists", []):
                key = clean_token(name)
                if key in targets:
                    references.setdefault(key, []).append(row["external_id"])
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
                    "person_id": pid,
                    "outcome": outcome,
                    "error": error or "",
                },
            )
    portrait_crops.backfill(db, set(person_ids))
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
    """Check listening matches before spending the provider budget on missing images."""
    with services.db.read() as conn:
        duos = services.db.tracks.preserved(conn)
    return links.match(
        services.db,
        provider,
        track_ids,
        force,
        duos,
        progress,
        budget=budget,
        artwork=False,
        missing_only=missing_only,
    )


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
    person_ids: Sequence[int] = (),
    missing_only=False,
    provider_track_ids=None,
    recheck_track_ids=None,
    categorise_genres=False,
):
    """Run independent providers, each spending its own budget on listening links first."""
    started = monotonic()
    providers = providers if providers is not None else services.providers()
    providers = [
        p
        for p in providers
        if match_tracks or isinstance(p, (ArtworkProvider, TrackArtworkProvider))
    ]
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
        duos = services.db.tracks.preserved(conn)
        existing_links = services.db.links.matched(conn) if recheck_track_ids is not None else {}

    def run_provider(provider):
        allowance = _lookup_allowance(
            provider, budget, services.config.enrichment.lookup_budget, len(providers) == 1
        )
        ids = provider_track_ids[provider.name] if provider_track_ids is not None else track_ids
        listening_ids = ids
        if recheck_track_ids is not None:
            listening_ids = [
                tid
                for tid in dict.fromkeys([*ids, *recheck_track_ids])
                if not any(
                    provider.name in existing_links.get(member, {})
                    for member in corpus.identity.members(tid)
                )
            ]
        result: dict[str, Any] = {
            "tracks": {
                "label": provider.label,
                "checked": 0,
                "skipped": 0,
                "matched": 0,
                "missed": 0,
                "failed": 0,
                "deferred": 0,
                "outcomes": [],
            },
            "genres": {},
            "covers": {},
            "people": dict(matched=0, missed=0, failed=0, deferred=0),
            "biographies": dict(matched=0, missed=0, failed=0, deferred=0),
        }
        links_done = not match_tracks
        try:
            with stage(
                progress,
                f"enrichment:{provider.name}",
                f"Update track links and artwork - {provider.label}",
            ) as current:
                notify = _artwork_notifier(current)

                current.update(track_links=0, track_images=0, artist_images=0)
                if match_tracks:
                    result["tracks"] = match_visible_tracks(
                        services,
                        provider,
                        listening_ids,
                        allowance,
                        force,
                        notify,
                        missing_only=missing_only,
                    )
                    links_done = True
                result["genres"] = _genre_metadata(
                    services, provider, ids, allowance, force, categorise_genres
                )
                if isinstance(provider, (ArtworkProvider, TrackArtworkProvider)):
                    # Successful catalogue matches often already include a cover. Only remaining
                    # image work competes with portraits and biographies for leftover requests.
                    with services.db.read() as conn:
                        matched = services.db.links.matched(conn)
                    cover_ids = [
                        tid
                        for tid in ids
                        if any(
                            provider.name in matched.get(member, {})
                            for member in corpus.identity.members(tid)
                        )
                    ]
                    result["covers"] = links.match(
                        services.db,
                        provider,
                        cover_ids,
                        False,
                        duos,
                        notify,
                        budget=allowance,
                        artwork=True,
                        missing_only=True,
                    )
                if isinstance(provider, ArtworkProvider):
                    if progress:
                        notify(
                            "artwork_phase",
                            {
                                "label": provider.label,
                                "detail": f"Checking artist photos for {len(set(person_ids)):,} people",
                            },
                        )
                    result["people"] = people(
                        services.db,
                        provider,
                        person_ids,
                        allowance,
                        force,
                        notify,
                        ids,
                        missing_only=missing_only,
                    )
                    if isinstance(provider, BiographyProvider) and progress:
                        notify(
                            "artwork_phase",
                            {
                                "label": provider.label,
                                "detail": "Checking saved artist biographies and refreshing eligible profiles",
                            },
                        )
                    result["biographies"] = biographies.enrich(
                        services.db,
                        provider,
                        person_ids,
                        allowance,
                        force,
                    )
                failures = sum(
                    result[key].get("failed", 0)
                    for key in ("tracks", "covers", "people", "biographies", "genres")
                )
                noun = "lookup" if failures == 1 else "lookups"
                current.update(warning=f"{failures} {noun} failed." if failures else "")
                result.update(current.summary)
        except Exception as error:
            # Unexpected optional provider failures must not discard other providers' results.
            result["error"] = f"{type(error).__name__}: {error}"
            section = "people" if links_done else "tracks"
            result[section]["failed"] = result[section].get("failed", 0) + 1
        return result | {"budget": allowance.limit, "used": allowance.used}

    if len(providers) > 1:
        with ThreadPoolExecutor(max_workers=len(providers), thread_name_prefix="provider") as pool:
            pending = {p.name: pool.submit(run_provider, p) for p in providers}
            results = {name: future.result() for name, future in pending.items()}
    else:
        results = {p.name: run_provider(p) for p in providers}
    genre_report = _categorise(services, track_ids, progress, categorise_genres)
    report = {
        "genres": genre_report,
        "providers": results,
        "budget": sum(r["budget"] for r in results.values()),
        "used": sum(r["used"] for r in results.values()),
        "seconds": round(monotonic() - started, 2),
    }
    for outcome in ("failed", "deferred"):
        report[outcome] = sum(
            r[section].get(outcome, 0)
            for r in results.values()
            for section in ("tracks", "covers", "people", "biographies", "genres")
        )
    report["completed"] = sum(
        r["tracks"].get("checked", 0)
        + r["covers"].get("checked", 0)
        + sum(
            r[section][outcome]
            for section in ("people", "biographies")
            for outcome in ("matched", "missed", "failed")
        )
        for r in results.values()
    )
    if progress and match_tracks:
        progress("artwork_enriched", report)
    return report


def optional(services, track_ids, progress=None, *, recheck_track_ids=None):
    """Enrich fresh finds and recheck ranked missing links within the same provider budgets."""
    if not track_ids and not recheck_track_ids:
        return dict(providers={}, budget=0, used=0, seconds=0, failed=0, deferred=0, completed=0)
    try:
        return enrich(
            services,
            track_ids,
            progress,
            missing_only=True,
            recheck_track_ids=recheck_track_ids,
            categorise_genres=True,
        )
    except Exception as error:
        report = {
            "failed": 1,
            "deferred": len(track_ids),
            "error": f"{type(error).__name__}: {error}",
        }
        with stage(progress, "enrichment", "Find listening links and artwork") as task:
            task.status = "failed"
            task("artwork_failed", report)
            task.update(warning=report["error"])
        return report


def person_due(old, config, *, force=False, missing_only=False):
    if missing_only and old and old["url"]:
        return False
    if not old or force:
        return True
    until = _person_retry_at(old, config)
    return not until or until <= datetime.now(UTC)


def _person_retry_at(old, config):
    checked = parse(old["checked_at"])
    wait = (
        timedelta(days=30)
        if old["outcome"] == "matched" and old["url"]
        else timedelta(hours=config.error_cooldown_hours)
        if old["outcome"] == "failed"
        else timedelta(hours=config.artwork_cooldown_hours)
    )
    return checked + max(wait, links.LOOKUP_COOLDOWN) if checked else None


def queue_cooldowns(conn, providers, items, identities):
    """Annotate a page from individual saved lookups, independently of the ranking cache."""
    track_ids = {tid for identity in identities.values() for tid in identity["equivalent_ids"]}
    people = [
        person
        for item in items
        for role in ("credits", "dj_people")
        for person in item["facts"][role]
        if not person.get("artwork")
    ]
    attempts = {
        (row["track_id"], row["provider"]): row
        for row in conn.execute(
            "SELECT track_id, provider, attempted_at, outcome, consecutive_failures FROM link_attempts "
            "WHERE track_id IN (SELECT value FROM json_each(?))",
            (json.dumps(sorted(track_ids)),),
        )
    }
    portraits = {
        (row["person_id"], row["provider"]): row
        for row in conn.execute(
            "SELECT person_id, provider, checked_at, outcome, url FROM person_artwork "
            "WHERE person_id IN (SELECT value FROM json_each(?))",
            (json.dumps(sorted({p["person_id"] for p in people})),),
        )
    }
    now_utc = datetime.now(UTC)

    def track_retry_at(members, provider):
        latest = max(
            (attempts[tid, provider.name] for tid in members if (tid, provider.name) in attempts),
            key=lambda row: row["attempted_at"],
            default=None,
        )
        if not latest or not (checked := parse(latest["attempted_at"])):
            return None
        if latest["outcome"] == "failed":
            return checked + links.error_delay(provider, latest["consecutive_failures"])
        return checked + links.retry_delay(
            provider, artwork=latest["outcome"] == "matched", missing_only=True
        )

    def annotate(target, deadlines):
        # A provider without a completed lookup is immediately eligible.
        earliest = min((deadline or now_utc for deadline in deadlines), default=now_utc)
        if earliest > now_utc:
            target["artwork_retry_at"] = earliest.isoformat()

    for item in items:
        members = identities[item["track_id"]]["equivalent_ids"]
        annotate(item, (track_retry_at(members, provider) for provider in providers))
    for person in people:
        annotate(
            person,
            (
                _person_retry_at(old, provider.config)
                if (old := portraits.get((person["person_id"], provider.name)))
                else None
                for provider in providers
                if isinstance(provider, ArtworkProvider)
            ),
        )


def pending_images(services, corpus, track_ids, person_ids):
    """Cache-only eligibility for individual images, including saved misses and errors."""
    providers = services.providers()
    tracks, people_ids = set(), set()
    with services.db.read() as conn:
        duos = services.db.tracks.preserved(conn)
        photos = {
            (r["person_id"], r["provider"]): dict(r)
            for r in conn.execute("SELECT * FROM person_artwork")
        }
    for provider in providers:
        if not isinstance(provider, (ArtworkProvider, TrackArtworkProvider)):
            continue
        due = links.pending_artwork_ids(services.db, provider, track_ids, duos)
        members = {member for tid in due for member in corpus.identity.members(tid)}
        tracks.update(tid for tid in track_ids if tid in members)
        if isinstance(provider, ArtworkProvider):
            people_ids.update(
                pid
                for pid in person_ids
                if person_due(photos.get((pid, provider.name)), provider.config, missing_only=True)
            )
    return {"tracks": sorted(tracks), "people": sorted(people_ids)}


def _artwork_notifier(current):
    found_links, track_images, artist_images = set(), set(), set()

    def notify(event, payload):
        if event == "link_matched" and payload["outcome"] == "matched":
            found_links.add(payload["track_id"])
            if payload.get("image_found"):
                track_images.add(payload["track_id"])
        elif event == "person_artwork" and payload["outcome"] == "matched":
            artist_images.add(payload["person_id"])
        counts = dict(
            track_links=len(found_links),
            track_images=len(track_images),
            artist_images=len(artist_images),
        )
        current.summary.update(counts)
        current(event, payload | counts)

    return notify


def _lookup_allowance(provider, budget, default, single_provider):
    limit = provider.config.lookup_budget
    if limit is None:
        limit = budget.limit if budget is not None else default
    allowance = budget if budget is not None and single_provider else LookupBudget(limit)
    return allowance


def _genre_metadata(services, provider, ids, allowance, force, enabled):
    if not enabled:
        return {}
    from crate_digger.genres.enrichment import collect

    with services.db.read() as conn:
        policy = services.db.genres.policy(conn)
    return collect(services, provider, ids, allowance, force) if policy.enabled else {}


def _categorise(services, track_ids, progress, enabled):
    if not enabled:
        return {}
    from crate_digger.genres.enrichment import categorise

    return categorise(services, track_ids, progress)
