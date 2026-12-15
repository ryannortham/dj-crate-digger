"""Persist local face detection once per portrait URL; reads never fetch images."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

import httpx

from crate_digger.integrations.yunet import detect
from crate_digger.text.timeutil import now, parse

HOSTS = {"resources.tidal.com", "geo-media.beatport.com", "i1.sndcdn.com", "i2.sndcdn.com"}


def valid_artwork_url(url: str) -> bool:
    parts = urlsplit(url)
    return (
        parts.scheme == "https"
        and parts.hostname in HOSTS
        and not parts.username
        and not parts.password
        and not parts.port
    )


def fetch(url: str) -> bytes:
    if not valid_artwork_url(url):
        raise ValueError("Unsupported portrait URL")
    # Do not follow redirects to untrusted hosts. Bound transfer size and duration.
    with httpx.stream("GET", url, timeout=15, follow_redirects=False) as response:
        response.raise_for_status()
        data = bytearray()
        for chunk in response.iter_bytes():
            data.extend(chunk)
            if len(data) > 8_000_000:
                raise ValueError("Portrait exceeds image size limit")
        return bytes(data)


def backfill(db, person_ids=None) -> dict:
    with db.read() as conn:
        rows = conn.execute(
            "SELECT person_id, url FROM person_artwork WHERE url IS NOT NULL"
        ).fetchall()
        cached = {r["url"]: dict(r) for r in conn.execute("SELECT * FROM portrait_crops")}
    urls = dict.fromkeys(
        r["url"] for r in rows if person_ids is None or r["person_id"] in person_ids
    )
    counts = {"processed": 0, "failed": 0, "skipped": 0}
    due = []
    for url in urls:
        previous = cached.get(url)
        checked = parse(previous["checked_at"]) if previous else None
        if previous and (
            previous["geometry"] or (checked and datetime.now(UTC) - checked < timedelta(days=1))
        ):
            counts["skipped"] += 1
        else:
            due.append(url)

    def analyse(url):
        try:
            return url, json.dumps(detect(fetch(url))), None
        except Exception as exc:
            return url, None, type(exc).__name__

    with ThreadPoolExecutor(max_workers=6) as pool:
        for url, geometry, error in pool.map(analyse, due):
            counts["processed" if geometry else "failed"] += 1
            with db.connect() as conn:
                conn.execute(
                    "INSERT INTO portrait_crops VALUES (?, ?, ?, ?) ON CONFLICT(url) DO UPDATE SET "
                    "geometry=excluded.geometry, error=excluded.error, checked_at=excluded.checked_at",
                    (url, geometry, error, now()),
                )
    return counts
