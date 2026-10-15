"""Links from tracks to providers, and provider playlists, shared by every provider."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

from crate_digger.app.progress import Progress
from crate_digger.db import Database
from crate_digger.models.tracklist import TrackRef
from crate_digger.providers.matching import best_match
from crate_digger.providers.provider import PlaylistTarget, Provider
from crate_digger.text.timeutil import parse


def match(
    db: Database,
    provider: Provider,
    track_ids: list[int],
    force: bool = False,
    duos: Sequence[str] = (),
    progress: Progress | None = None,
) -> dict:
    """Link tracks to the provider, searching misses again only after its cooldown.

    A miss is stored as a link without an ID, so the cooldown survives.
    """
    cooldown = timedelta(days=provider.config.search_cooldown_days)
    with db.connect() as conn:
        rows = [db.tracks.get(conn, track_id) for track_id in track_ids]
        links = db.links.for_provider(conn, provider.name)

    def is_due(track_id: int) -> bool:
        link = links.get(track_id)
        if link and link.external_id:
            return False
        checked = parse(link.checked_at) if link else None
        return force or not checked or checked + cooldown < datetime.now(UTC)

    due = [row for row in rows if row and is_due(row["id"])]
    matched = 0
    for index, row in enumerate(due, start=1):
        candidates = provider.search(TrackRef(row["artist"], row["title"]))
        result = best_match(candidates, row["artist"], row["title"], duos)
        found = result if result and result[1] >= provider.config.match_threshold else None
        with db.connect() as conn:
            db.links.set(
                conn,
                row["id"],
                provider.name,
                found[0].external_id if found else None,
                found[0].url if found else None,
                result[1] if result else None,
            )
        matched += bool(found)
        if progress:
            progress(
                "link_matched",
                {
                    "label": provider.label,
                    "done": index,
                    "total": len(due),
                    "track": f"{row['artist']} - {row['title']}",
                    "outcome": "matched" if found else "no match",
                },
            )
    return {"label": provider.label, "checked": len(due), "matched": matched}


def sync_playlist(
    db: Database,
    provider: Provider,
    track_ids: list[int],
    dry_run: bool = False,
    progress: Progress | None = None,
) -> dict:
    """Set the provider's playlist to the linked tracks among these, in this order."""
    if not isinstance(provider, PlaylistTarget):
        raise ValueError(f"{provider.label} has no playlist")
    with db.connect() as conn:
        links = db.links.for_provider(conn, provider.name)
    ordered = list(
        dict.fromkeys(
            str(link.external_id)
            for track_id in track_ids
            if (link := links.get(track_id)) and link.external_id
        )
    )[: provider.config.queue_tracks]
    result = provider.sync(ordered, provider.playlist_name, dry_run)
    if progress:
        progress("playlist_synced", {"label": provider.label} | result | {"dry_run": dry_run})
    return {"label": provider.label} | result | {"dry_run": dry_run}
