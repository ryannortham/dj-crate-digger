"""Fetching tracklists from every enabled source, each with its own plan and feeds."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from crate_digger.app.progress import Progress
from crate_digger.db import Database, searches
from crate_digger.discovery.search_plan import choose_searches, plan_searches, search_candidates
from crate_digger.discovery.source import FetchConfig, SourceBlocked, TracklistSource
from crate_digger.ranking.corpus import Corpus
from crate_digger.text.timeutil import parse


def requested_artists(artists: list[str] | None) -> list[str] | None:
    if artists is None:
        return None
    if (
        not isinstance(artists, list)
        or not artists
        or any(not isinstance(name, str) or not name.strip() for name in artists)
    ):
        raise ValueError("Choose at least one person to search; names must be non-empty text.")
    return list(dict.fromkeys(name.strip() for name in artists))


def fetch(
    db: Database,
    config: FetchConfig,
    sources: list[TracklistSource],
    artists: list[str] | None = None,
    progress: Progress | None = None,
    dry_run: bool = False,
    prepare_only: bool = False,
    *,
    catalogue=None,
) -> dict:
    """Run each source in turn; one blocked source does not stop the others.

    The run is blocked when any source is. A dry run returns each source's plan (whom to
    search, in order, and why) without searching.
    """
    artists = requested_artists(artists)
    if prepare_only and artists is not None:
        raise ValueError("Preparing suggestions cannot include an explicit artist list.")
    results = {
        source.name: fetch_source(
            db, config, source, artists, progress, dry_run, prepare_only, catalogue=catalogue
        )
        for source in sources
    }
    if dry_run:
        return {"dry_run": True, "sources": results}
    if prepare_only:
        return {
            "status": "done",
            "prepared": True,
            "sources": results,
        }
    return {
        "status": "blocked" if any(r["status"] == "blocked" for r in results.values()) else "done",
        "sources": results,
        "tracklists": sum(r.get("tracklists", 0) for r in results.values()),
        "tracks": sum(r.get("tracks", 0) for r in results.values()),
    }


def _due(feed: dict, config: FetchConfig, now: datetime) -> bool:
    """A feed is due when never read, when its last read failed, or after the cooldown."""
    checked = parse(feed["checked_at"])
    if checked is None or feed["outcome"] != "read":
        return True
    return checked + timedelta(hours=config.feed_cooldown_hours) <= now


def _people_plan(conn, config, settings, source, now, corpus, limit, include_waiting):
    if not include_waiting:
        return plan_searches(conn, config, settings, limit, source, now, corpus=corpus), []
    candidates = search_candidates(
        conn, config, settings, source, now, include_cooling=True, corpus=corpus
    )
    plan = choose_searches([row for row in candidates if not row["waiting_until"]], settings, limit)
    waiting = sorted(
        (row for row in candidates if row["waiting_until"]),
        key=lambda row: (-row["collection"], row["name"]),
    )
    return plan, waiting


def fetch_source(
    db: Database,
    config: FetchConfig,
    source: TracklistSource,
    artists: list[str] | None = None,
    progress: Progress | None = None,
    dry_run: bool = False,
    prepare_only: bool = False,
    *,
    catalogue=None,
) -> dict:
    """Search people for one source (if it can), then read its followed feeds that are due.

    Requested artists search people only. Every track of each new tracklist is stored.
    """
    artists = requested_artists(artists)
    stop_after = len(artists) if artists is not None else config.max_search_targets
    searches_people = "people" in source.capabilities
    reads_feeds = "feeds" in source.capabilities and not artists
    now = datetime.now(UTC)

    def load_corpus(conn):
        return catalogue(conn) if catalogue else Corpus(conn, db.settings.taste(conn))

    selection = {"method": "requested"}
    waiting = []
    with db.read() as conn:
        corpus = load_corpus(conn)
        before_tracks = corpus.identity.groups.keys()
        plan: list[dict] = []
        if artists and searches_people:
            plan = [
                {"name": name, "pool": "requested", "reason": "Requested by name."}
                for name in artists
            ]
        elif searches_people:
            settings = db.settings.taste(conn)
            plan, waiting = _people_plan(
                conn,
                config,
                settings,
                source.name,
                now,
                corpus,
                stop_after if prepare_only else stop_after * 3,
                dry_run or prepare_only,
            )
            selection = {"method": "deterministic"}
        known = db.tracklists.known_urls(conn, source.name)
        followed = db.feeds.followed(conn, source.name) if reads_feeds else []
    due = [feed for feed in followed if _due(feed, config, now)]
    label = {"label": source.label}
    if dry_run or prepare_only:
        return label | {
            "can_search_people": searches_people,
            "stop_after": stop_after,
            "plan": plan,
            "selection": selection,
            "waiting": waiting,
            "feeds": [
                {
                    "feed": f["feed"],
                    "label": f["label"],
                    "due": f in due,
                    "checked_at": f["checked_at"],
                }
                for f in followed
            ],
        }
    stored = {"tracklists": 0, "tracks": 0, "unidentified_tracks": 0}
    stored_ids = []
    observed_signals = {}

    def save(conn, tracklist) -> int:
        tracklist_id = db.tracklists.save(conn, tracklist)
        stored_ids.append(tracklist_id)
        for entry in tracklist.entries:
            for name, value in entry.signals.items():
                if value is not None:
                    observed_signals.setdefault(name, set()).add(
                        (entry.track.artist, entry.track.title)
                    )
        kept = len(db.tracklists.tracks_in(conn, tracklist_id))
        stored["tracklists"] += 1
        stored["tracks"] += kept
        stored["unidentified_tracks"] += len(tracklist.entries) - kept
        return kept

    names = [entry["name"] for entry in plan]
    checks: list[dict] = []
    blocked, reason = False, ""
    if names:
        if progress:
            progress("plan_chosen", label | {"count": len(names), "stop_after": stop_after})
        result = source.search(names, known, stop_after, progress)
        checks, blocked, reason = result.checks, result.blocked, result.reason
        with db.connect() as conn:
            for tracklist in result.tracklists:
                save(conn, tracklist)
            for check in result.checks:
                person_id = db.people.get_or_create(conn, str(check["artist"]))
                if person_id is not None:
                    stamp = datetime.now(UTC).isoformat()
                    db.people.record_search_target_check(
                        conn, person_id, source.name, str(check["outcome"]), stamp
                    )
                    check["search_id"] = searches.record(conn, person_id, source.name, stamp, check)

    feeds, feed_blocked, feed_reason = _fetch_feeds(
        db, source, [] if blocked else due, save, progress
    )
    blocked = blocked or feed_blocked
    reason = feed_reason or reason

    if not names and not followed:
        reason = reason or "no people to search and no followed feeds"
    with db.read() as conn:
        corpus = load_corpus(conn)
        found = {
            corpus.identity.representative[t]
            for sid in stored_ids
            for t in corpus.list_tracks.get(sid, [])
        }
        eligible = set(corpus.candidates())
        eligible = {t for t in eligible if not corpus.producer(t)[0]}
        found &= eligible
        new = found - before_tracks
        selected_by_name = {p["name"]: p for p in plan}
        actual = [selected_by_name.get(str(c.get("artist")), {}) for c in checks]
        measurement = {
            "reported_signals": {name: len(tracks) for name, tracks in observed_signals.items()},
            "selected_people": len(plan),
            "actually_searched": len(checks),
            "searched_top": sum(p.get("pool") == "yield" for p in actual),
            "searched_exploration": sum(p.get("pool") == "explore" for p in actual),
            "tracklist_ids": sorted(set(stored_ids)),
            "logical_tracklists": len(
                {corpus.source_identity.representative[s] for s in stored_ids}
            ),
            "distinct_eligible_find_ids": sorted(found),
            "new_eligible_find_ids": sorted(new),
            "new_finds_per_searched_person": round(len(new) / len(checks), 3) if checks else None,
            "unknown_outcomes": len(found - set(corpus.review_labels)),
        }
    return (
        label
        | stored
        | {
            "status": "blocked" if blocked else "done",
            "plan": plan,
            "selection": selection,
            "measurement": measurement,
            "searched": checks,
            "feeds": feeds,
            "reason": reason,
        }
    )


def _fetch_feeds(db, source, due, save, progress):
    blocked, reason = False, ""
    label = {"label": source.label}
    feeds: list[dict] = []
    for feed in due:
        outcome, tracks, message = "read", 0, ""
        try:
            tracklist = source.read_feed(feed["feed"])
        except SourceBlocked as error:
            outcome, message, blocked, reason = "blocked", str(error), True, str(error)
        except Exception as error:
            outcome, message = "error", f"{type(error).__name__}: {error}"
        with db.connect() as conn:
            if outcome == "read":
                tracklist.feed, tracklist.kind = feed["feed"], feed["kind"]
                tracks = save(conn, tracklist)
            db.feeds.record_check(conn, source.name, feed["feed"], outcome)
        feeds.append(
            {
                "feed": feed["feed"],
                "label": feed["label"],
                "outcome": outcome,
                "tracks": tracks,
                "message": message,
            }
        )
        if progress:
            progress(
                "feed_read", label | {"feed": feed["label"], "outcome": outcome, "tracks": tracks}
            )
        if blocked:
            break

    return feeds, blocked, reason
