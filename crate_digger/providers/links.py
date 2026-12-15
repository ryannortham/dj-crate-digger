"""Links from tracks to providers, shared by every provider."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

from crate_digger.app.progress import Progress
from crate_digger.db import Database
from crate_digger.db.identity import TrackIdentity
from crate_digger.models.tracklist import TrackRef
from crate_digger.providers.lookups import lookups
from crate_digger.providers.matching import best_match, version_credits_match
from crate_digger.providers.provider import (
    ArtworkProvider,
    Candidate,
    LookupBudget,
    LookupDeferred,
    Provider,
    ReferenceResolver,
    TrackArtworkProvider,
)
from crate_digger.text.timeutil import parse

LOOKUP_COOLDOWN = timedelta(hours=1)


def _cover_evidence(link, image, title):
    evidence = dict(link.evidence or {})
    candidate = dict(
        evidence.get("candidate") or asdict(Candidate(link.external_id, link.url, title))
    )
    evidence["candidate"] = candidate | {"artwork_url": image}
    evidence["artwork_checked"] = True
    evidence.setdefault("method", "stored")
    return evidence


def match(
    db: Database,
    provider: Provider,
    track_ids: list[int],
    force: bool = False,
    duos: Sequence[str] = (),
    progress: Progress | None = None,
    budget: LookupBudget | None = None,
    artwork: bool = False,
    missing_only: bool = False,
) -> dict:
    """Link tracks to the provider, searching misses again only after its cooldown.

    A miss is stored as a link without an ID, so the cooldown survives.
    """
    rows, due, current, references, identity, stored = _plan(
        db, provider, track_ids, force, duos, artwork, missing_only
    )
    counts = dict(
        matched=0, missed=0, failed=0, replaced=0, invalidated=0, unavailable=0, deferred=0
    )
    outcomes = []

    def lookup(row):
        return _lookup(provider, row, artwork, budget, current, references, duos)

    for index, (row, result) in enumerate(lookups(provider, due, lookup), start=1):
        old = current(row["id"])
        found, score, evidence = None, None, None
        if (
            isinstance(provider, ReferenceResolver)
            and not provider.search_without_references
            and not references.get(row["id"])
            and not (artwork and isinstance(provider, TrackArtworkProvider))
        ):
            with db.connect() as conn:
                db.links.attempt(
                    conn,
                    row["id"],
                    provider.name,
                    "unavailable",
                    equivalent_ids=identity.members(row["id"]),
                )
            counts["unavailable"] += 1
            outcomes.append(
                {
                    "track_id": row["id"],
                    "outcome": "unavailable",
                    "reason": "No source media reference; use links backfill",
                    "preserved_link": bool(old and old.external_id),
                }
            )
            continue
        try:
            found, score, evidence = result.result()
            outcome = "matched" if found else "missed"
            with db.connect() as conn:
                _save_match(
                    db, conn, provider, row, identity, stored, artwork, found, score, evidence
                )
                db.links.attempt(
                    conn,
                    row["id"],
                    provider.name,
                    outcome,
                    equivalent_ids=identity.members(row["id"]),
                )
            counts[outcome] += 1
            if old and old.external_id:
                counts["invalidated"] += not bool(found)
                counts["replaced"] += bool(
                    found and (found.external_id, found.url) != (old.external_id, old.url)
                )
            entry = {"track_id": row["id"], "outcome": outcome}
        except LookupDeferred:
            outcome = "deferred"
            counts["deferred"] += 1
            entry = {"track_id": row["id"], "outcome": "deferred"}
        except Exception as error:
            # A failed request is not evidence that a working match disappeared.
            outcome = "failed"
            message = f"{type(error).__name__}: {error}"
            with db.connect() as conn:
                db.links.attempt(
                    conn,
                    row["id"],
                    provider.name,
                    outcome,
                    message,
                    equivalent_ids=identity.members(row["id"]),
                )
            counts["failed"] += 1
            entry = {
                "track_id": row["id"],
                "outcome": outcome,
                "error": message,
                "preserved_link": bool(old and old.external_id),
            }
        outcomes.append(entry)
        if progress:
            progress(
                "link_matched",
                {
                    "label": provider.label,
                    "track_id": row["id"],
                    "image_found": bool(found and found.artwork_url),
                    "done": index,
                    "total": len(due),
                    "track": f"{row['artist']} - {row['title']}",
                    "outcome": outcome,
                    "error": entry.get("error", ""),
                },
            )
    return {
        "label": provider.label,
        "checked": len(due) - counts["deferred"],
        "skipped": len(rows) - len(due),
        **counts,
        "outcomes": outcomes,
        "status": "partial" if counts["failed"] else "done",
    }


def pending_artwork_ids(db, provider, track_ids, duos=()):
    """Read the same eligibility plan as matching, without catalogue calls or writes."""
    _, due, _, _, _, _ = _plan(db, provider, track_ids, False, duos, True, True)
    return [row["id"] for row in due]


def retry_delay(provider, *, artwork, missing_only):
    cooldown = (
        timedelta(hours=provider.config.artwork_cooldown_hours)
        if artwork and isinstance(provider, (ArtworkProvider, TrackArtworkProvider))
        else timedelta(days=provider.config.search_cooldown_days)
    )
    return max(LOOKUP_COOLDOWN, cooldown) if missing_only else cooldown


def error_delay(provider, failures):
    hours = max(
        provider.config.error_cooldown_hours,
        (1, 24, 168, 720)[min(max(failures, 1), 4) - 1],
    )
    return timedelta(hours=hours)


def _plan(db, provider, track_ids, force, duos, artwork, missing_only):
    cooldown = retry_delay(provider, artwork=artwork, missing_only=missing_only)
    with db.connect() as conn:
        rows = [db.tracks.get(conn, track_id) for track_id in dict.fromkeys(track_ids)]
        stored = db.links.for_provider(conn, provider.name)
        attempts = {
            r["track_id"]: dict(r)
            for r in conn.execute("SELECT * FROM link_attempts WHERE provider=?", (provider.name,))
        }
        identity = TrackIdentity.load(conn)
        references = (
            {
                r["id"]: db.links.references(conn, identity.members(r["id"]), provider.name)
                for r in rows
                if r
            }
            if isinstance(provider, ReferenceResolver)
            and not (artwork and isinstance(provider, TrackArtworkProvider))
            else {}
        )

    def group_links(track_id):
        return [stored[t] for t in identity.members(track_id) if t in stored]

    def current(track_id):
        known = group_links(track_id)
        successful = [link for link in known if link.external_id]
        return max(successful or known, key=lambda link: link.checked_at, default=None)

    def is_due(row) -> bool:
        link = current(row["id"])
        if artwork and isinstance(provider, TrackArtworkProvider):
            known_ids = {item.external_id for item in group_links(row["id"]) if item.external_id}
            if len(known_ids) != 1:
                return False
        if missing_only and link and (link.evidence or {}).get("candidate", {}).get("artwork_url"):
            return False
        if force:
            return True
        attempt = max(
            (attempts[t] for t in identity.members(row["id"]) if t in attempts),
            key=lambda a: a["attempted_at"],
            default=None,
        )
        if _attempt_cooling(provider, attempt, bool(references.get(row["id"])), artwork, cooldown):
            return False
        known = group_links(row["id"])
        if len({(link.external_id, link.url) for link in known if link.external_id}) > 1:
            return True
        link = current(row["id"])
        if link and link.external_id:
            if (
                artwork
                and isinstance(provider, (ArtworkProvider, TrackArtworkProvider))
                and (
                    not (link.evidence or {}).get("artwork_checked")
                    or (
                        not (link.evidence or {}).get("candidate", {}).get("artwork_url")
                        and (checked := parse(link.checked_at)) is not None
                        and checked + cooldown <= datetime.now(UTC)
                    )
                )
            ):
                return True
            if link.evidence and link.evidence.get("method") == "search":
                candidate = Candidate(**link.evidence["candidate"])
                result = best_match([candidate], row["artist"], row["title"], duos)
                return result is None or result[1] < provider.config.match_threshold
            return False
        checked = parse(link.checked_at) if link else None
        return not checked or checked + cooldown <= datetime.now(UTC)

    due = []
    seen = set()
    for row in rows:
        if row and identity.representative[row["id"]] not in seen and is_due(row):
            due.append(row)
            seen.add(identity.representative[row["id"]])
    return rows, due, current, references, identity, stored


def _lookup(provider, row, artwork, budget, current, references, duos):
    found, score, evidence = None, None, None
    if artwork and isinstance(provider, TrackArtworkProvider):
        old = current(row["id"])
        if not old or not old.external_id:
            return found, score, evidence
        image = provider.track_artwork(old.external_id, budget)
        # Cover refresh cannot replace or invalidate the known listening match.
        evidence = _cover_evidence(old, image, row["title"])
        found = Candidate(
            old.external_id,
            old.url,
            evidence["candidate"].get("title") or row["title"],
            artwork_url=image,
        )
        return found, old.score, evidence
    if (
        isinstance(provider, ReferenceResolver)
        and not provider.search_without_references
        and not references[row["id"]]
    ):
        return found, score, evidence

    track = TrackRef(row["artist"], row["title"])
    if isinstance(provider, ReferenceResolver):
        found = provider.resolve(track, references[row["id"]], budget=budget)
        if found and not version_credits_match(track.title, found.title):
            found = None
        method = (found.provenance.get("method") if found else None) or "reference"
        if found and method == "search":
            result = best_match([found], track.artist, track.title, duos)
            score = result[1] if result else None
            if score is None or score < provider.config.match_threshold:
                found = None
    else:
        if budget is not None and not isinstance(provider, ArtworkProvider):
            budget.take()
        candidates = (
            provider.search_artwork(track, budget)
            if budget is not None and isinstance(provider, ArtworkProvider)
            else provider.search(track)
        )
        result = best_match(candidates, row["artist"], row["title"], duos)
        score = result[1] if result else None
        found = result[0] if result and result[1] >= provider.config.match_threshold else None
        method = "search"
    if found:
        parsed = urlsplit(found.url)
        if (
            not found.external_id
            or parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username
            or parsed.password
        ):
            raise ValueError("Provider returned an invalid link")
        evidence = {
            "artwork_checked": isinstance(provider, (ArtworkProvider, TrackArtworkProvider)),
            "method": method,
            "candidate": asdict(found),
            "target": {"artist": row["artist"], "title": row["title"]},
        }
    return found, score, evidence


def _save_match(db, conn, provider, row, identity, stored, artwork, found, score, evidence):
    for member in set([row["id"], *(t for t in identity.members(row["id"]) if t in stored)]):
        if artwork and isinstance(provider, TrackArtworkProvider):
            previous = stored.get(member)
            if previous and previous.external_id:
                db.links.set(
                    conn,
                    member,
                    provider.name,
                    previous.external_id,
                    previous.url,
                    previous.score,
                    _cover_evidence(previous, found.artwork_url, row["title"]),
                )
            continue
        db.links.set(
            conn,
            member,
            provider.name,
            found.external_id if found else None,
            found.url if found else None,
            score,
            evidence,
        )
        if found is not None and found.genres is not None:
            db.genres.observe(
                conn,
                member,
                provider.name,
                found.external_id,
                [asdict(term) for term in found.genres],
                getattr(provider, "genre_priority", 0),
            )
            db.genres.attempt(conn, member, provider.name, "matched" if found.genres else "empty")


def _attempt_cooling(provider, attempt, has_references, artwork, cooldown):
    if attempt and attempt["outcome"] == "failed":
        attempted = parse(attempt["attempted_at"])
        wait = error_delay(provider, attempt["consecutive_failures"])
        if attempted and attempted + wait > datetime.now(UTC):
            return True
    if (
        attempt
        and attempt["outcome"] == "unavailable"
        and not getattr(provider, "search_without_references", False)
        and not has_references
        and not (artwork and isinstance(provider, TrackArtworkProvider))
    ):
        attempted = parse(attempt["attempted_at"])
        if attempted and attempted + cooldown > datetime.now(UTC):
            return True
    return False
