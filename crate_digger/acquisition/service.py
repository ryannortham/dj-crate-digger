"""Explicit acquisition services; ordinary reads never acquire or judge."""

import hashlib
import json
from uuid import uuid4

from crate_digger.db import downloads
from crate_digger.db.identity import TrackIdentity
from crate_digger.providers.provider import DownloadSessionProvider
from crate_digger.text.timeutil import now


class DownloadConflict(ValueError):
    pass


class DownloadUnavailable(RuntimeError):
    pass


def coordinator(services):
    worker = getattr(services, "download_coordinator", None)
    if worker is None or not worker.started:
        raise DownloadUnavailable(
            "Downloads are unavailable. Start the configured application backend."
        )
    return worker


def ready(services):
    cfg = services.config
    if not cfg.acquisition.enabled:
        return "Enable downloads in Settings → Connections."
    if not cfg.acquisition.exclusive_imports:
        return "Confirm exclusive access to the music destination in acquisition settings."
    for kind, section in (("downloader", cfg.downloaders), ("importer", cfg.importers)):
        enabled = [services._plugin(kind, name) for name, c in section.items() if c.enabled]
        if len(enabled) != 1:
            return f"Enable exactly one {kind} connection."
        if hints := enabled[0].health():
            return " ".join(hints)
        if kind == "downloader" and enabled[0].uses_provider_session:
            providers = [
                services._plugin("provider", name)
                for name in enabled[0].providers
                if name in cfg.enabled_providers()
            ]
            if not providers:
                return "Enable a supported provider connection for downloads."
            for provider in providers:
                if isinstance(provider, DownloadSessionProvider) and not provider.health():
                    break
            else:
                return "Connect the download provider in Settings → Connections."
    return None


def check_connection(services, downloader):
    if not downloader.uses_provider_session:
        return downloader.check()
    for name in downloader.providers:
        if name not in services.config.enabled_providers():
            continue
        provider = services._plugin("provider", name)
        if isinstance(provider, DownloadSessionProvider):
            try:
                session = provider.download_session()
            except Exception:
                raise ValueError(
                    f"Reconnect {provider.label} in Connections, then retry."
                ) from None
            return downloader.check_session(session)
    raise ValueError("Enable the provider connection used for downloads, then retry.")


def selection(services, conn, track_id, identity=None):
    identity = identity or TrackIdentity.load(conn)
    if track_id not in identity.representative:
        raise KeyError("Track not found")
    members = list(identity.members(track_id))
    key = str(min(members))
    supported = set()
    for name, config in services.config.downloaders.items():
        if config.enabled:
            supported.update(services._plugin("downloader", name).providers)
    matches = {}
    for r in conn.execute(
        "SELECT provider,external_id FROM track_links WHERE track_id IN (SELECT value FROM json_each(?)) AND external_id IS NOT NULL",
        (json.dumps(members),),
    ):
        if r["provider"] in supported and r["provider"] in services.config.enabled_providers():
            matches.setdefault(r["provider"], set()).add(r["external_id"])
    if not matches:
        return members, key, None, "No saved match on an enabled download provider."
    if len(matches) != 1 or len(next(iter(matches.values()))) != 1:
        return members, key, None, "Conflicting saved matches; recheck track links."
    provider = next(iter(matches))
    return members, key, (provider, next(iter(matches[provider]))), None


def related(conn, members, match=None, statuses=None):
    args = [json.dumps(members)]
    sql = "SELECT * FROM download_jobs WHERE (track_id IN (SELECT value FROM json_each(?))"
    if match:
        sql += " OR (provider=? AND external_id=?)"
        args.extend(match)
    sql += ")"
    if statuses:
        sql += " AND status IN (SELECT value FROM json_each(?))"
        args.append(json.dumps(statuses))
    sql += " ORDER BY created_at DESC LIMIT 1"
    row = conn.execute(sql, args).fetchone()
    return downloads.decode(row) if row else None


def add(services, track_ids, request_key, again=False):
    if not track_ids or len(track_ids) > 500 or not request_key or len(request_key) > 200:
        raise ValueError("Supply 1–500 track IDs and a request key.")
    payload = {"track_ids": list(dict.fromkeys(track_ids)), "again": again}
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    with services.db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        previous = conn.execute(
            "SELECT * FROM download_requests WHERE key=?", (request_key,)
        ).fetchone()
        if previous:
            if previous["hash"] != digest:
                raise DownloadConflict("Request key already used with different arguments.")
            return json.loads(previous["result"])
        worker = coordinator(services)
        if reason := ready(services):
            raise DownloadUnavailable(reason)
        downloader = next(
            services._plugin("downloader", n)
            for n, c in services.config.downloaders.items()
            if c.enabled
        )
        result = {"items": []}
        identity = services._library_cache.catalogue(conn).identity
        for tid in payload["track_ids"]:
            try:
                members, key, match, reason = selection(services, conn, tid, identity)
            except KeyError:
                result["items"].append({"track_id": tid, "reason": "Track not found"})
                continue
            active = related(conn, members, match, downloads.ACTIVE)
            completed = related(conn, members, match, ("succeeded",))
            owned = conn.execute(
                "SELECT 1 FROM tracks WHERE id IN (SELECT value FROM json_each(?)) AND owned=1",
                (json.dumps(members),),
            ).fetchone()
            if active or (completed and not again):
                result["items"].append(
                    {"track_id": tid, "job": active or completed, "existing": True}
                )
                continue
            if owned and not again:
                reason = "Already owned; use Download again deliberately."
            if reason:
                result["items"].append({"track_id": tid, "reason": reason})
                continue
            job_id = uuid4().hex
            conn.execute(
                "INSERT INTO download_jobs(id,track_id,provider,external_id,recording_key,status,again,created_at,updated_at,detail) VALUES(?,?,?,?,?,'queued',?,?,?,?)",
                (
                    job_id,
                    tid,
                    *match,
                    key,
                    int(again),
                    now(),
                    now(),
                    json.dumps({"request_options": downloader.request_options()}),
                ),
            )
            job = downloads.get(conn, job_id)
            downloads.event(conn, job)
            result["items"].append({"track_id": tid, "job": job})
        conn.execute(
            "INSERT INTO download_requests VALUES(?,?,?)", (request_key, digest, json.dumps(result))
        )
    worker.notify()
    return result


def mutate(services, job_id, action, request_key):
    digest = hashlib.sha256(f"{action}:{job_id}".encode()).hexdigest()
    if not request_key or len(request_key) > 200:
        raise ValueError("Supply a request key.")
    with services.db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        previous = conn.execute(
            "SELECT * FROM download_requests WHERE key=?", (request_key,)
        ).fetchone()
        if previous:
            if previous["hash"] != digest:
                raise DownloadConflict("Request key already used with different arguments.")
            return json.loads(previous["result"])
        worker = coordinator(services)
        job = downloads.get(conn, job_id)
        if action == "retry":
            if reason := ready(services):
                raise DownloadUnavailable(reason)
            if job["status"] not in ("failed", "blocked", "cancelled"):
                raise ValueError("Only failed, blocked or cancelled downloads can be retried.")
            members, key, match, _ = selection(services, conn, job["track_id"])
            other = related(conn, members, (job["provider"], job["external_id"]), downloads.ACTIVE)
            if other and other["id"] != job_id:
                raise DownloadConflict("An equivalent download is already active.")
            conn.execute(
                "UPDATE download_jobs SET cancel_requested=0,recording_key=? WHERE id=?",
                (key, job_id),
            )
            job = downloads.change(conn, job_id, status="queued")
        elif job["status"] in downloads.ACTIVE:
            conn.execute("UPDATE download_jobs SET cancel_requested=1 WHERE id=?", (job_id,))
            job = downloads.change(
                conn, job_id, status="cancelled" if job["status"] != "running" else None
            )
        conn.execute(
            "INSERT INTO download_requests VALUES(?,?,?)", (request_key, digest, json.dumps(job))
        )
    worker.notify()
    return job


def listing(
    services,
    tab="on-deck",
    limit=50,
    offset=0,
    search="",
    *,
    artists=None,
    genres=None,
    contains=None,
    outcomes=None,
    filter_options=False,
):
    if tab not in ("on-deck", "history"):
        raise ValueError("Choose On Deck or History.")
    if not 1 <= limit <= 200 or offset < 0:
        raise ValueError("Invalid page bounds.")
    terminal = ("succeeded", "failed", "cancelled")
    if outcomes and (tab != "history" or not set(outcomes).issubset(terminal)):
        raise ValueError("Choose completed, failed or cancelled outcomes in History.")
    if tab == "on-deck":
        page = services._library_cache.read(
            "reviewed",
            limit=None,
            offset=0,
            verdicts=["up"],
            search=search,
            artists=artists,
            genres=genres,
            contains=contains,
            filter_options=filter_options,
        )
        with services.db.read() as conn:
            identity = services._library_cache.catalogue(conn).identity
            completed = {
                identity.representative.get(row["track_id"], row["track_id"])
                for row in conn.execute(
                    "SELECT track_id FROM download_jobs WHERE status='succeeded' "
                    "UNION SELECT l.track_id FROM track_links l JOIN download_jobs d "
                    "ON d.provider=l.provider AND d.external_id=l.external_id "
                    "WHERE d.status='succeeded'"
                )
            }
            page["items"] = [
                row
                for row in page["items"]
                if identity.representative.get(row["track_id"], row["track_id"]) not in completed
                and any(
                    link.get("provider") == "tidal" and link.get("url")
                    for link in row.get("links", [])
                )
            ]
            page["total"] = len(page["items"])
            page["items"] = page["items"][offset : offset + limit]
            page["limit"], page["offset"] = limit, offset
            for row in page["items"]:
                members, _, match, reason = selection(services, conn, row["track_id"], identity)
                job = related(conn, members, match, (*downloads.ACTIVE, "succeeded"))
                row["download"] = job
                row["download_reason"] = reason or ("Already owned" if row.get("owned") else None)
                row["downloadable"] = not job and not row["download_reason"]
        return page | {"unavailable": ready(services)}
    with services.db.read() as conn:
        rows = conn.execute(
            "SELECT d.*,t.artist,t.title FROM download_jobs d JOIN tracks t ON t.id=d.track_id "
            "WHERE d.status IN (SELECT value FROM json_each(?)) ORDER BY d.created_at DESC,d.id DESC",
            (json.dumps(outcomes or terminal),),
        )
        items = [downloads.decode(r) for r in rows]
        # Reuse the catalogue without rebuilding artist and listening indexes
        # for every page while a batch is completing.
        corpus = services._library_cache.catalogue(conn)
        reviewed_at = {
            corpus.identity.representative[row["track_id"]]: row["reviewed_at"]
            for row in conn.execute(
                "SELECT track_id, reviewed_at FROM reviews ORDER BY reviewed_at, track_id"
            )
        }
    tracks = []
    if items:
        tracks = services._genre_labels(
            {
                "items": [
                    {
                        "track_id": job["track_id"],
                        "artist": job["artist"],
                        "title": job["title"],
                        "reviewed_at": reviewed_at.get(
                            corpus.identity.representative[job["track_id"]]
                        ),
                        "facts": corpus.facts(job["track_id"]),
                        "links": corpus.links(job["track_id"]),
                    }
                    for job in items
                ]
            }
        )["items"]
    filtered = services._library_cache.filter_tracks(
        tracks,
        corpus,
        search=search,
        artists=artists,
        genres=genres,
        contains=contains,
        filter_options=filter_options,
    )
    matched = {track["track_id"]: track for track in filtered["items"]}
    items = [
        job | {"track": matched[job["track_id"]]} for job in items if job["track_id"] in matched
    ]
    result = {
        "items": items[offset : offset + limit],
        "total": len(items),
        "failed": sum(job["status"] == "failed" for job in items),
        "limit": limit,
        "offset": offset,
        "unavailable": ready(services),
    }
    if filter_options:
        result["filter_options"] = filtered["filter_options"]
    return result
