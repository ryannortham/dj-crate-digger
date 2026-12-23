"""Prepare sets once, keep an editable draft, then import exactly that draft."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from crate_digger.app import digs
from crate_digger.app.connections import BusyError
from crate_digger.collection.genres import artist_genre_tags
from crate_digger.db import digs as storage
from crate_digger.db import searches
from crate_digger.discovery.search_plan import choose_searches, cooldown_hours, search_candidates
from crate_digger.discovery.source import SourceBlocked
from crate_digger.text.timeutil import now, parse

if TYPE_CHECKING:
    from crate_digger.app.progress import Progress
    from crate_digger.app.services import Services


def source_for(services: Services, source: str | None):
    sources = [s for s in services.tracklist_sources(source) if "people" in s.capabilities]
    if not sources:
        raise ValueError("Connect a tracklist source that searches people to start a dig.")
    return sources[0]


def config_hash(source) -> str:
    return hashlib.sha256(source.config.model_dump_json().encode()).hexdigest()


def fresh(services: Services, source, cache: dict | None) -> bool:
    checked_at = parse(cache["checked_at"]) if cache else None
    return bool(
        cache
        and checked_at
        and cache["config_hash"] == config_hash(source)
        and checked_at + timedelta(hours=services.config.fetch.search_cache_hours)
        > datetime.now(UTC)
    )


def _editable(conn, source: str) -> None:
    row = conn.execute(
        "SELECT commit_result, starting FROM dig_drafts WHERE source=?", (source,)
    ).fetchone()
    if row and (row["commit_result"] or row["starting"]):
        raise BusyError("This dig has been imported. Start it again to finish its recommendations.")


def _known(services, conn, source) -> set[str]:
    return {
        source.canonical_url(url) for url in services.db.tracklists.known_urls(conn, source.name)
    }


def show(services: Services, source: str | None = None) -> dict:
    sources = [s for s in services.tracklist_sources() if "people" in s.capabilities]
    choices = [{"name": s.name, "label": s.label} for s in sources]
    if not sources:
        return {"sources": [], "selectors": [], "source": "", "exists": False}
    plugin = source_for(services, source)
    with services.db.read() as conn:
        draft = conn.execute("SELECT * FROM dig_drafts WHERE source=?", (plugin.name,)).fetchone()
        known = _known(services, conn, plugin) if not (draft and draft["commit_result"]) else set()
        summaries = {
            row["url"]: {
                "url": row["url"],
                "title": row["title"],
                "recorded_at": row["recorded_at"],
                "tracks": row["tracks"],
            }
            for row in conn.execute(
                "SELECT url, json_extract(payload, '$.title') AS title, "
                "json_extract(payload, '$.recorded_at') AS recorded_at, "
                "json_array_length(payload, '$.entries') AS tracks "
                "FROM dig_set_cache WHERE source=?",
                (plugin.name,),
            )
        }
        providers = {p.name: p for p in services.providers()}
        corpus = services._library_cache.catalogue(conn)
        genre_tags = artist_genre_tags(
            conn, corpus.identity, corpus.credits, services.config.enabled_collections()
        )
        items: list[dict] = []
        for row in storage.selectors(conn, plugin.name):
            cache = storage.search(conn, plugin.name, row["person_id"])
            urls = json.loads(cache["urls"]) if cache else []
            available = [summaries[u] for u in urls if u in summaries and u not in known]
            items.append(
                digs.person(corpus, providers, row["person_id"])
                | {
                    "manual": bool(row["manual"]),
                    "genre_tags": genre_tags.get(row["person_id"], []),
                    "included": bool(row["included"]),
                    "removed": bool(row["removed"]),
                    "status": "empty"
                    if row["status"] == "ready" and not available
                    else row["status"],
                    "error": row["error"],
                    "verdict": row["verdict"],
                    "profile_url": row["profile_url"],
                    "artwork": json.loads(row["artwork"])
                    if row["artwork"]
                    else corpus.person(row["person_id"])["artwork"],
                    "checked_at": cache["checked_at"] if cache else None,
                    "sets": available,
                }
            )
    active = [r for r in items if r["included"] and not r["removed"]]
    remaining = services.config.fetch.max_search_targets
    for item in items:
        item["in_batch"] = False
    for item in active:
        if item["manual"]:
            item["in_batch"] = True
        elif item["status"] not in {"empty", "deferred"} and remaining:
            item["in_batch"] = True
            remaining -= 1
    pending = any(r["status"] in {"queued", "preparing"} for r in active)
    ready = [r for r in active if r["in_batch"] and r["status"] == "ready" and r["sets"]]
    urls = {s["url"] for r in ready for s in r["sets"]}
    if draft and (draft["starting"] or draft["commit_result"]) and draft["start_selection"]:
        selection = json.loads(draft["start_selection"])
        selected = {r["person_id"] for r in selection}
        ready = [r for r in ready if r["person_id"] in selected]
        urls = {u for r in selection for u in r["urls"]}
    return {
        "sources": choices,
        "source": plugin.name,
        "label": plugin.label,
        "verification_url": plugin.verification_url,
        "exists": draft is not None,
        "created_at": draft["created_at"] if draft else None,
        "imported": bool(draft and draft["commit_result"]),
        "locked": bool(draft and draft["starting"]),
        "selectors": items,
        "pending": pending,
        "busy": services.operation_lock.locked(),
        "set_count": len(urls),
        "selector_count": len(ready),
        "target_count": services.config.fetch.max_search_targets,
        "can_start": bool(urls) or bool(draft and draft["commit_result"]),
    }


def reserve_start(services: Services, source: str | None = None) -> str:
    """Freeze the visible ready sets before waiting for the current source request to finish."""
    plugin = source_for(services, source)
    with services.db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        draft = conn.execute("SELECT * FROM dig_drafts WHERE source=?", (plugin.name,)).fetchone()
        if draft and draft["starting"]:
            raise BusyError("This dig is already starting.")
        state = show(services, plugin.name)
        if not state["can_start"]:
            raise ValueError("Include at least one ready set before starting.")
        selection = (
            draft["start_selection"]
            if draft and draft["commit_result"] and draft["start_selection"]
            else json.dumps(
                [
                    {"person_id": r["person_id"], "urls": [s["url"] for s in r["sets"]]}
                    for r in state["selectors"]
                    if r["in_batch"] and r["status"] == "ready" and r["sets"]
                ]
            )
        )
        conn.execute(
            "UPDATE dig_drafts SET starting=1, start_selection=? WHERE source=?",
            (selection, plugin.name),
        )
    return plugin.name


def release_start(services: Services, source: str) -> None:
    with services.db.connect() as conn:
        conn.execute("UPDATE dig_drafts SET starting=0 WHERE source=?", (source,))


def _insert(services, conn, source, person_id: int, *, manual: bool = False, refresh=False):
    position = conn.execute(
        "SELECT COALESCE(MAX(position), 0)+1 FROM dig_selectors WHERE source=?", (source.name,)
    ).fetchone()[0]
    cache = storage.search(conn, source.name, person_id)
    status = "ready" if manual and fresh(services, source, cache) and not refresh else "queued"
    conn.execute(
        "INSERT INTO dig_selectors (source, person_id, position, manual, status, refresh) "
        "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(source, person_id) DO NOTHING",
        (source.name, person_id, position, manual, status, refresh),
    )


def _due(services, conn, source, person_id):
    check = conn.execute(
        "SELECT checked_at, outcome FROM search_target_checks WHERE source=? AND person_id=?",
        (source, person_id),
    ).fetchone()
    skip = conn.execute(
        "SELECT until FROM selector_cooldowns WHERE source=? AND person_id=?",
        (source, person_id),
    ).fetchone()
    deadlines = []
    if check and (checked_at := parse(check["checked_at"])) is not None:
        deadlines.append(
            checked_at + timedelta(hours=cooldown_hours(services.config.fetch, check["outcome"]))
        )
    if skip and (until := parse(skip["until"])) is not None:
        deadlines.append(until)
    return all(deadline <= datetime.now(UTC) for deadline in deadlines)


def enqueue(
    services: Services,
    source: str | None = None,
    refresh: bool = False,
    *,
    fill_only: bool = False,
) -> dict:
    plugin = source_for(services, source)
    with services.db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        _editable(conn, plugin.name)
        conn.execute(
            "INSERT INTO dig_drafts (source, created_at) VALUES (?, ?) ON CONFLICT DO NOTHING",
            (plugin.name, now()),
        )
        rows = storage.selectors(conn, plugin.name)
        for row in rows:
            if fill_only or not row["included"] or row["removed"]:
                continue
            if refresh or (
                row["status"] in {"ready", "empty"}
                and not fresh(services, plugin, storage.search(conn, plugin.name, row["person_id"]))
                and (row["manual"] or _due(services, conn, plugin.name, row["person_id"]))
            ):
                conn.execute(
                    "UPDATE dig_selectors SET status='queued', error=NULL, refresh=? "
                    "WHERE source=? AND person_id=? AND status!='preparing'",
                    (refresh, plugin.name, row["person_id"]),
                )
        _fill_queue(services, conn, plugin, clear_empty=fill_only)
    return show(services, plugin.name)


def _fill_queue(
    services, conn, plugin, excluded: set[int] | None = None, *, clear_empty=False
) -> None:
    """Append eligible reserves for vacant automatic slots, keeping the saved draft intact."""
    rows = storage.selectors(conn, plugin.name)
    known = _known(services, conn, plugin)
    cached_urls = {
        r["url"]
        for r in conn.execute("SELECT url FROM dig_set_cache WHERE source=?", (plugin.name,))
    }
    available = cached_urls - known
    slots = 0
    empty = set()
    for row in rows:
        if excluded and row["person_id"] in excluded:
            continue
        if not row["included"] or row["removed"]:
            continue
        pid = row["person_id"]
        status = row["status"]
        if status == "ready":
            cache = storage.search(conn, plugin.name, pid)
            if not cache or available.isdisjoint(json.loads(cache["urls"])):
                status = "empty"
        if status == "empty" and clear_empty and not row["verdict"]:
            empty.add(pid)
        elif not row["manual"] and status not in {"empty", "deferred"}:
            slots += 1
    # Release just the draft positions. The recorded per-source check keeps these
    # artists out of the plan until their cooldown expires, even across visits.
    if empty:
        conn.executemany(
            "DELETE FROM dig_selectors WHERE source=? AND person_id=?",
            [(plugin.name, pid) for pid in empty],
        )
    missing = services.config.fetch.max_search_targets - slots
    if missing <= 0:
        return
    # Match a new batch's bounded reserve allowance; preparation still stops at the target.
    allowance = missing * 3
    candidates = search_candidates(
        conn, services.config.fetch, services.db.settings.taste(conn), plugin.name
    )
    eligible = {p["person_id"] for p in candidates}
    for row in rows:
        if (
            allowance
            and row["status"] == "deferred"
            and not row["removed"]
            and row["person_id"] in eligible
        ):
            conn.execute(
                "UPDATE dig_selectors SET status='queued', included=1, error=NULL "
                "WHERE source=? AND person_id=?",
                (plugin.name, row["person_id"]),
            )
            allowance -= 1
    existing = {row["person_id"] for row in rows} - empty
    plan = choose_searches(
        [p for p in candidates if p["person_id"] not in existing],
        services.db.settings.taste(conn),
        allowance,
    )
    for person in plan:
        _insert(services, conn, plugin, person["person_id"])


def add(
    services: Services,
    name: str,
    source: str | None = None,
    refresh: bool = False,
    profile_url: str | None = None,
    artwork: list | None = None,
) -> dict:
    from urllib.parse import urlsplit

    from crate_digger.providers.portrait_crops import valid_artwork_url

    name = name.strip()
    if not name or len(name) > 200:
        raise ValueError("Enter a name between 1 and 200 characters")
    if profile_url is not None:
        parts = urlsplit(profile_url)
        if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
            raise ValueError("Profile URL must use https://")
    if artwork is not None:
        for item in artwork:
            if not isinstance(item, dict):
                raise ValueError("Invalid artwork entry")
            url = item.get("url")
            if url is not None and (not isinstance(url, str) or not valid_artwork_url(url)):
                raise ValueError("Unsupported artwork URL")
    plugin = source_for(services, source)
    with services.db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        _editable(conn, plugin.name)
        conn.execute(
            "INSERT INTO dig_drafts (source, created_at) VALUES (?, ?) ON CONFLICT DO NOTHING",
            (plugin.name, now()),
        )
        pid = services.db.people.get_or_create(conn, name)
        if pid is None:
            raise ValueError("Enter an artist or DJ name")
        conn.execute(
            "DELETE FROM selector_cooldowns WHERE source=? AND person_id=?", (plugin.name, pid)
        )
        _insert(services, conn, plugin, pid, manual=True, refresh=refresh)
        row = next(r for r in storage.selectors(conn, plugin.name) if r["person_id"] == pid)
        status = row["status"]
        if status != "preparing":
            status = (
                "ready"
                if not refresh and fresh(services, plugin, storage.search(conn, plugin.name, pid))
                else "queued"
            )
        conn.execute(
            "UPDATE dig_selectors SET manual=1, included=1, removed=0, verdict=NULL, "
            "feedback_before=NULL, status=?, error=NULL, refresh=?, "
            "profile_url=COALESCE(?, profile_url), artwork=COALESCE(?, artwork) "
            "WHERE source=? AND person_id=?",
            (
                status,
                refresh,
                profile_url,
                json.dumps(artwork) if artwork else None,
                plugin.name,
                pid,
            ),
        )
    return show(services, plugin.name)


def remove(services: Services, person_id: int, source: str | None = None) -> dict:
    plugin = source_for(services, source)
    with services.db.connect() as conn:
        _editable(conn, plugin.name)
        changed = conn.execute(
            "UPDATE dig_selectors SET included=0, removed=1 WHERE source=? AND person_id=?",
            (plugin.name, person_id),
        ).rowcount
        if not changed:
            raise KeyError("Selector not in this dig")
    return show(services, plugin.name)


def _pref(conn, pid):
    row = conn.execute(
        "SELECT preference, updated_at FROM person_prefs WHERE person_id=? AND role='dj'", (pid,)
    ).fetchone()
    return dict(row) if row else None


def _restore(services, conn, row, before):
    pid, source = row["person_id"], row["source"]
    if before.get("written_pref") and _pref(conn, pid) == before["written_pref"]:
        conn.execute("DELETE FROM person_prefs WHERE person_id=? AND role='dj'", (pid,))
        if before["pref"]:
            conn.execute(
                "INSERT INTO person_prefs (person_id, role, preference, updated_at, scope) "
                "VALUES (?, 'dj', ?, ?, 'dj')",
                (pid, before["pref"]["preference"], before["pref"]["updated_at"]),
            )
    if before.get("written_until"):
        current = conn.execute(
            "SELECT until FROM selector_cooldowns WHERE source=? AND person_id=?", (source, pid)
        ).fetchone()
        if current and current["until"] == before["written_until"]:
            conn.execute(
                "DELETE FROM selector_cooldowns WHERE source=? AND person_id=?", (source, pid)
            )
            if before["cooldown"]:
                conn.execute(
                    "INSERT INTO selector_cooldowns VALUES (?, ?, ?)",
                    (source, pid, before["cooldown"]),
                )
    conn.execute(
        "UPDATE dig_selectors SET included=?, removed=?, verdict=NULL, feedback_before=NULL "
        "WHERE source=? AND person_id=?",
        (before["included"], before["removed"], source, pid),
    )


def review(services: Services, person_id: int, verdict: str, source: str | None = None) -> dict:
    if verdict not in {"up", "down", "dismiss", "clear"}:
        raise ValueError("Verdict must be up, down, dismiss or clear")
    plugin = source_for(services, source)
    with services.db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        _editable(conn, plugin.name)
        row = next(
            (r for r in storage.selectors(conn, plugin.name) if r["person_id"] == person_id), None
        )
        if not row:
            raise KeyError("Selector not in this dig")
        if row["feedback_before"]:
            _restore(services, conn, row, json.loads(row["feedback_before"]))
        if verdict != "clear":
            restored = next(
                r for r in storage.selectors(conn, plugin.name) if r["person_id"] == person_id
            )
            cooldown = conn.execute(
                "SELECT until FROM selector_cooldowns WHERE source=? AND person_id=?",
                (plugin.name, person_id),
            ).fetchone()
            before = {
                "pref": _pref(conn, person_id),
                "cooldown": cooldown[0] if cooldown else None,
                "included": restored["included"],
                "removed": restored["removed"],
            }
            if verdict in {"up", "down"}:
                pref = "more" if verdict == "up" else "less"
                if (
                    verdict == "up"
                    and before["pref"]
                    and before["pref"]["preference"] == "favourite"
                ):
                    pref = "favourite"
                services.db.people.set_pref(conn, row["name"], "dj", pref)
                before["written_pref"] = _pref(conn, person_id)
            else:
                until = (
                    datetime.now(UTC)
                    + timedelta(hours=services.config.fetch.selector_skip_cooldown_hours)
                ).isoformat()
                conn.execute(
                    "INSERT INTO selector_cooldowns VALUES (?, ?, ?) ON CONFLICT(source, person_id) DO UPDATE SET until=excluded.until",
                    (plugin.name, person_id, until),
                )
                before["written_until"] = until
            conn.execute(
                "UPDATE dig_selectors SET verdict=?, included=?, feedback_before=? WHERE source=? AND person_id=?",
                (verdict, verdict == "up", json.dumps(before), plugin.name, person_id),
            )
    return show(services, plugin.name)


def prepare(services: Services, source: str | None, progress: Progress | None = None) -> dict:
    plugin = source_for(services, source)
    with plugin.prepare_session():
        return _prepare(services, plugin, progress)


def cache_next(services: Services, source: str, progress: Progress | None = None) -> dict:
    """Warm the next draft alongside assessment, preserving the imported selection."""
    plugin = source_for(services, source)
    with services.db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        draft = conn.execute(
            "SELECT start_selection FROM dig_drafts WHERE source=?", (source,)
        ).fetchone()
        excluded = (
            {row["person_id"] for row in json.loads(draft["start_selection"] or "[]")}
            if draft
            else set()
        )
        conn.execute(
            "INSERT INTO dig_drafts (source, created_at) VALUES (?, ?) ON CONFLICT DO NOTHING",
            (source, now()),
        )
        _fill_queue(services, conn, plugin, excluded)
    with plugin.prepare_session():
        result = _prepare(services, plugin, progress, excluded=excluded)
    # Completion may queue portraits before this slower source search finishes.
    # Leave its ready selectors queued for the serial portrait/cache-only pass.
    with services.db.connect() as conn:
        conn.execute(
            "UPDATE dig_selectors SET status='queued' WHERE source=? AND status='ready' "
            "AND included=1 AND removed=0 AND EXISTS (SELECT 1 FROM dig_drafts "
            "WHERE source=? AND starting=0 AND commit_result IS NULL)",
            (source, source),
        )
    return result


def _prepare(
    services: Services, plugin, progress: Progress | None, *, excluded: set[int] | None = None
) -> dict:
    failed, blocked = False, False
    while True:
        state = show(services, plugin.name)
        if excluded is None and (state["locked"] or state["imported"]):
            break
        rows = [
            r
            for r in state["selectors"]
            if r["included"]
            and not r["removed"]
            and (excluded is None or r["person_id"] not in excluded)
        ]
        if excluded is not None and state["imported"]:
            # The visible imported draft retains its original sets for the current
            # dig. Shared sets already imported must not fill next-batch slots.
            with services.db.read() as conn:
                known = _known(services, conn, plugin)
            rows = [
                row
                | {"sets": [s for s in row["sets"] if plugin.canonical_url(s["url"]) not in known]}
                for row in rows
            ]
        waiting = [r for r in rows if r["status"] == "queued"]
        queued = next((r for r in waiting if r["manual"]), waiting[0] if waiting else None)
        if queued is None:
            break
        if (
            not queued["manual"]
            and sum(r["status"] == "ready" and bool(r["sets"]) and not r["manual"] for r in rows)
            >= services.config.fetch.max_search_targets
        ):
            with services.db.connect() as conn:
                conn.execute(
                    "UPDATE dig_selectors SET status='deferred', included=0 WHERE source=? AND manual=0 AND status='queued'",
                    (plugin.name,),
                )
            continue
        pid = queued["person_id"]
        with services.db.connect() as conn:
            changed = conn.execute(
                "UPDATE dig_selectors SET status='preparing' WHERE source=? AND person_id=? "
                "AND included=1 AND removed=0 AND status='queued'",
                (plugin.name, pid),
            ).rowcount
            if not changed:
                continue
            selector = conn.execute(
                "SELECT refresh FROM dig_selectors WHERE source=? AND person_id=?",
                (plugin.name, pid),
            ).fetchone()
            cache = storage.search(conn, plugin.name, pid)
            known = _known(services, conn, plugin)
            cached = storage.sets(conn, plugin.name, config_hash(plugin))
        try:
            if cache is not None and not selector["refresh"] and fresh(services, plugin, cache):
                urls = [u for u in json.loads(cache["urls"]) if u not in known and u in cached]
            else:
                urls = _discover_selector(services, plugin, queued, known, cached, progress)
            with services.db.connect() as conn:
                conn.execute(
                    "UPDATE dig_selectors SET status=?, error=NULL, refresh=0 WHERE source=? AND person_id=?",
                    ("ready" if urls else "empty", plugin.name, pid),
                )
            if progress:
                progress("dig_selector_prepared", {"artist": queued["name"], "count": len(urls)})
        except Exception as error:
            is_blocked = isinstance(error, SourceBlocked)
            message = services.db.runs.redactor.text(str(error))
            with services.db.connect() as conn:
                conn.execute(
                    "UPDATE dig_selectors SET status=?, error=?, refresh=0 WHERE source=? AND person_id=?",
                    ("blocked" if is_blocked else "failed", message, plugin.name, pid),
                )
                if is_blocked:
                    conn.execute(
                        "UPDATE dig_selectors SET status='blocked', error=? WHERE source=? AND status='queued'",
                        (message, plugin.name),
                    )
            failed, blocked = True, blocked or is_blocked
            if is_blocked:
                break
    return {
        "status": "blocked" if blocked else "failed" if failed else "done",
        "dig": show(services, plugin.name),
    }


def consume(services: Services, source: str | None, progress: Progress | None = None) -> dict:
    plugin = source_for(services, source)
    with services.db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        draft = conn.execute(
            "SELECT commit_result, start_selection FROM dig_drafts WHERE source=?", (plugin.name,)
        ).fetchone()
        if draft and draft["commit_result"]:
            return json.loads(draft["commit_result"])
        state = show(services, plugin.name)
        if not state.get("can_start"):
            raise ValueError("Include at least one ready set before starting.")
        selection = {
            r["person_id"]: set(r["urls"]) for r in json.loads(draft["start_selection"] or "[]")
        }
        cached = storage.sets(conn, plugin.name)
        known = _known(services, conn, plugin)
        receipts, ids, tracks = [], [], 0
        imported = {}
        total = len({url for urls in selection.values() for url in urls} - known)
        for row in state["selectors"]:
            if row["person_id"] not in selection:
                continue
            found = []
            for summary in row["sets"]:
                url = summary["url"]
                if url not in selection[row["person_id"]]:
                    continue
                if url in imported:
                    found.append(summary | {"tracklist_id": imported[url]})
                    continue
                if url in known:
                    continue
                tracklist = cached[url]
                sid = services.db.tracklists.save(conn, tracklist)
                known.add(url)
                imported[url] = sid
                ids.append(sid)
                tracks += len(tracklist.entries)
                found.append(summary | {"tracklist_id": sid})
            cache = storage.search(conn, plugin.name, row["person_id"])
            if cache and cache["search_id"]:
                conn.execute(
                    "UPDATE person_searches SET sets=? WHERE id=?",
                    (json.dumps(found), cache["search_id"]),
                )
                receipts.append(
                    {
                        "artist": row["name"],
                        "outcome": "productive" if found else "empty",
                        "sets": found,
                        "search_id": cache["search_id"],
                    }
                )
        fetched = {
            "status": "done",
            "tracklists": len(ids),
            "tracks": tracks,
            "sources": {
                plugin.name: {
                    "label": plugin.label,
                    "status": "done",
                    "tracklists": len(ids),
                    "tracks": tracks,
                    "searched": receipts,
                    "measurement": {"tracklist_ids": ids},
                }
            },
        }
        conn.execute(
            "UPDATE dig_drafts SET commit_result=? WHERE source=?",
            (json.dumps(fetched), plugin.name),
        )
    # Publish only after the import transaction commits; progress uses its own connection.
    if progress:
        for index, url in enumerate(imported, 1):
            tracklist = cached[url]
            progress(
                "set_imported",
                {
                    "title": tracklist.title,
                    "tracks": len(tracklist.entries),
                    "done": index,
                    "total": total,
                },
            )
        progress(
            "stage_progress",
            {
                "name": "Import selected sets",
                "detail": "Selected sets imported",
                "done": len(ids),
                "total": total,
                "unit": "sets",
            },
        )
    return fetched


def prepare_next(services: Services, source: str) -> None:
    """Persist one next batch for the preparation worker, reusing ready set caches."""
    enqueue(services, source)
    with services.db.connect() as conn:
        # Ready leftovers still need a preparation pass to warm their portraits. The
        # normal cache/cooldown checks avoid searching their already-prepared sets again.
        conn.execute(
            "UPDATE dig_selectors SET status='queued' WHERE source=? "
            "AND included=1 AND removed=0 AND status='ready'",
            (source,),
        )


def finish(services: Services, source: str | None):
    plugin = source_for(services, source)
    with services.db.connect() as conn:
        draft = conn.execute(
            "SELECT start_selection FROM dig_drafts WHERE source=?", (plugin.name,)
        ).fetchone()
        selected = json.loads(draft["start_selection"] or "[]") if draft else []
        conn.executemany(
            "DELETE FROM dig_selectors WHERE source=? AND person_id=?",
            [(plugin.name, r["person_id"]) for r in selected],
        )
        conn.execute(
            "DELETE FROM dig_selectors WHERE source=? AND "
            "(included=0 OR removed=1 OR status IN ('empty', 'deferred'))",
            (plugin.name,),
        )
        if conn.execute("SELECT 1 FROM dig_selectors WHERE source=?", (plugin.name,)).fetchone():
            conn.execute(
                "UPDATE dig_drafts SET commit_result=NULL, start_selection=NULL, starting=0, "
                "created_at=? "
                "WHERE source=?",
                (datetime.now(UTC).isoformat(), plugin.name),
            )
        else:
            conn.execute("DELETE FROM dig_drafts WHERE source=?", (plugin.name,))
        conn.executemany(
            "DELETE FROM dig_set_cache WHERE source=? AND url=?",
            [(plugin.name, url) for url in _known(services, conn, plugin)],
        )


def _discover_selector(services, plugin, queued, known, cached, progress):
    pid = queued["person_id"]
    if progress:
        progress("dig_selector_preparing", {"artist": queued["name"], "label": plugin.label})
    result = plugin.prepare(queued["name"], known, cached, progress)
    with services.db.connect() as conn:
        for tracklist in result.tracklists:
            if tracklist.entries:
                storage.save_set(
                    conn,
                    tracklist,
                    plugin.canonical_url(tracklist.url),
                    config_hash(plugin),
                )
    if result.blocked:
        raise SourceBlocked(result.reason or "The tracklist source is blocked")
    if result.reason or any(c.get("outcome") not in {"productive", "empty"} for c in result.checks):
        raise RuntimeError(result.reason or "The set search did not finish")
    urls = list(
        dict.fromkeys(
            plugin.canonical_url(t.url)
            for t in result.tracklists
            if t.entries and plugin.canonical_url(t.url) not in known
        )
    )
    stamp = now()
    outcome = "productive" if urls else "empty"
    with services.db.connect() as conn:
        check = {
            "outcome": outcome,
            "sets": [
                {"url": t.url, "title": t.title, "recorded_at": t.recorded_at}
                for t in result.tracklists
                if t.entries
            ],
        }
        search_id = searches.record(conn, pid, plugin.name, stamp, check)
        services.db.people.record_search_target_check(conn, pid, plugin.name, outcome, stamp)
        conn.execute(
            "INSERT INTO dig_search_cache (source, person_id, checked_at, outcome, urls, config_hash, search_id) VALUES (?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(source, person_id) DO UPDATE SET checked_at=excluded.checked_at, outcome=excluded.outcome, urls=excluded.urls, config_hash=excluded.config_hash, search_id=excluded.search_id",
            (
                plugin.name,
                pid,
                stamp,
                outcome,
                json.dumps(urls),
                config_hash(plugin),
                search_id,
            ),
        )
    return urls
