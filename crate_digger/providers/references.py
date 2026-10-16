"""Refresh references for explicit tracks, through each source's normal page loader."""

from __future__ import annotations

import json
from dataclasses import asdict
from datetime import UTC, datetime, timedelta

from crate_digger.db.identity import TrackIdentity
from crate_digger.discovery.source import SourceBlocked
from crate_digger.text.timeutil import now, parse


def backfill(db, sources, provider, track_ids, fetch_config, force=False, progress=None):
    at = datetime.now(UTC)
    with db.connect() as conn:
        identity = TrackIdentity.load(conn)
        unknown = set(track_ids) - identity.tracks.keys()
        if unknown:
            raise ValueError(f"Unknown tracks: {sorted(unknown)}")
        checks = {
            r["track_id"]: dict(r)
            for r in conn.execute("SELECT * FROM media_checks WHERE provider=?", (provider.name,))
        }
        targets = set()
        for tid in track_ids:
            if db.links.references(conn, identity.members(tid), provider.name):
                continue
            check = checks.get(tid)
            stamp = parse(check["checked_at"]) if check else None
            hours = (
                provider.config.error_cooldown_hours
                if check and check["outcome"] == "failed"
                else provider.config.search_cooldown_days * 24
            )
            if force or not stamp or stamp + timedelta(hours=hours) <= at:
                targets.add(tid)
        by_page = {}
        for row in conn.execute(
            "SELECT s.*, st.track_id FROM tracklists s JOIN tracklist_tracks st ON st.tracklist_id=s.id ORDER BY s.id"
        ):
            for tid in targets:
                if row["track_id"] in identity.members(tid):
                    by_page.setdefault(row["id"], (dict(row), set()))[1].add(tid)
    plugins = {s.name: s for s in sources if "url" in s.capabilities}
    outcomes, loaded, found, failed, blocked = [], set(), set(), set(), set()
    for page_id, (page, ids) in by_page.items():
        source = plugins.get(page["source"])
        if source is None:
            continue
        with db.connect() as conn:
            until = parse(db.settings.get(conn, f"backoff:{source.name}"))
        if source.name in blocked or (until and until > at):
            blocked.add(source.name)
            failed.update(ids)
            outcomes.append({"tracklist_id": page_id, "outcome": "blocked", "source": source.name})
            continue
        try:
            listing = source.fetch(page["url"])
            if listing.source != source.name or source.canonical_url(
                listing.url
            ) != source.canonical_url(page["url"]):
                raise ValueError("Source returned a different page identity")
            with db.connect() as conn:
                for entry in listing.entries:
                    ref = entry.media_references.get(provider.name)
                    if not ref:
                        continue
                    stored = db.tracks.find(conn, entry.track.artist, entry.track.title)
                    if stored is None:
                        continue
                    for tid in ids:
                        if stored["id"] in identity.members(tid):
                            conn.execute(
                                "INSERT OR IGNORE INTO media_references VALUES (?, ?, ?, ?)",
                                (stored["id"], page_id, provider.name, ref),
                            )
                            found.add(tid)
                conn.execute(
                    "INSERT OR IGNORE INTO tracklist_observations VALUES (?, ?, ?)",
                    (page_id, listing.url, json.dumps(asdict(listing), sort_keys=True)),
                )
            loaded.update(ids)
            outcomes.append({"tracklist_id": page_id, "outcome": "read", "source": source.name})
        except SourceBlocked as error:
            blocked.add(source.name)
            failed.update(ids)
            with db.connect() as conn:
                db.settings.put(
                    conn,
                    f"backoff:{source.name}",
                    (at + timedelta(hours=fetch_config.blocked_backoff_hours)).isoformat(),
                )
            outcomes.append(
                {
                    "tracklist_id": page_id,
                    "outcome": "blocked",
                    "source": source.name,
                    "error": str(error),
                }
            )
        except Exception as error:
            failed.update(ids)
            outcomes.append(
                {
                    "tracklist_id": page_id,
                    "outcome": "failed",
                    "source": source.name,
                    "error": f"{type(error).__name__}: {error}",
                }
            )
        if progress:
            progress(
                "media_backfill",
                {"label": source.label, "outcome": outcomes[-1]["outcome"], "url": page["url"]},
            )
    with db.connect() as conn:
        for tid in targets:
            outcome = (
                "found"
                if tid in found
                else "failed"
                if tid in failed
                else "missing"
                if tid in loaded
                else "unavailable"
            )
            conn.execute(
                "INSERT INTO media_checks VALUES (?, ?, ?, ?) ON CONFLICT(track_id,provider) DO UPDATE SET outcome=excluded.outcome,checked_at=excluded.checked_at",
                (tid, provider.name, outcome, now()),
            )
    return {
        "provider": provider.name,
        "requested": len(track_ids),
        "checked": len(targets),
        "found": len(found),
        "failed": len(failed - found),
        "pages": outcomes,
        "status": "blocked" if blocked else "partial" if failed - found else "done",
    }
