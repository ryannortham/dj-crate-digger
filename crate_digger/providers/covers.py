"""Supplementary covers preserve the separate fallback-only listening-match contract."""

import json
from dataclasses import asdict
from datetime import UTC, datetime, timedelta

from crate_digger.models.tracklist import TrackRef
from crate_digger.providers.matching import best_match
from crate_digger.providers.provider import LookupDeferred
from crate_digger.text.timeutil import now, parse


def enrich(services, provider, corpus, track_ids, budget, force=False):
    counts = dict(matched=0, missed=0, failed=0, deferred=0)
    with services.db.connect() as conn:
        stored = {
            row["track_id"]: dict(row)
            for row in conn.execute(
                "SELECT * FROM track_artwork WHERE provider=?", (provider.name,)
            )
        }
    seen = set()
    for tid in track_ids:
        representative = corpus.identity.representative[tid]
        if representative in seen:
            continue
        seen.add(representative)
        old = next((stored[t] for t in corpus.identity.members(tid) if t in stored), None)
        if old and not force:
            wait = timedelta(
                hours=provider.config.error_cooldown_hours
                if old["outcome"] == "failed"
                else provider.config.artwork_cooldown_hours
            )
            checked = parse(old["checked_at"])
            if old["url"] or (checked and checked + wait > datetime.now(UTC)):
                continue
        track = corpus.tracks[tid]
        found = None
        try:
            matches = provider.search_artwork(TrackRef(track["artist"], track["title"]), budget)
            match = best_match(
                matches, track["artist"], track["title"], services.config.library.preserved_duos
            )
            found = match[0] if match and match[1] >= provider.config.match_threshold else None
            outcome = "matched" if found and found.artwork_url else "missed"
        except LookupDeferred:
            counts["deferred"] += 1
            continue
        except Exception:
            outcome = "failed"
        counts[outcome] += 1
        with services.db.connect() as conn:
            conn.execute(
                """INSERT INTO track_artwork VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(track_id, provider) DO UPDATE SET
                external_id=CASE WHEN excluded.outcome='failed' THEN track_artwork.external_id ELSE excluded.external_id END,
                url=CASE WHEN excluded.outcome='failed' THEN track_artwork.url ELSE excluded.url END,
                evidence=CASE WHEN excluded.outcome='failed' THEN track_artwork.evidence ELSE excluded.evidence END,
                outcome=excluded.outcome, checked_at=excluded.checked_at""",
                (
                    representative,
                    provider.name,
                    found.external_id if found else None,
                    found.artwork_url if found else None,
                    json.dumps(asdict(found)) if found else None,
                    outcome,
                    now(),
                ),
            )
    return counts
