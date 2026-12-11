"""Use the app's cached recommendation gate before spending on genre work."""


def filter_page(services, result, genre_id, limit, offset):
    if genre_id < 0 or offset < 0 or (limit is not None and limit < 1):
        raise ValueError("Invalid genre or pagination")
    with services.db.read() as conn:
        if genre_id and str(genre_id) not in services.db.genres.vocabulary(conn):
            raise ValueError("Choose an active genre")
    items = [
        row for row in result["items"] if (row.get("primary_genre") or {}).get("id", 0) == genre_id
    ]
    end = offset + limit if limit is not None else None
    return result | {
        "items": items[offset:end],
        "total": len(items),
        "limit": limit,
        "offset": offset,
    }


def recommended_ids(services, track_ids=None):
    if track_ids is None:
        result, _ = services._library_cache.snapshot("queue")
        return [row["track_id"] for row in result["items"]]
    ranker = services.ranker(services.judge(offline=True))
    identity = ranker.corpus.identity
    selected = {identity.representative[tid] for tid in track_ids}
    rows = ranker.queue(track_ids=selected)["items"]
    allowed = {row["track_id"] for row in rows}
    return [tid for tid in dict.fromkeys(track_ids) if identity.representative[tid] in allowed]


def untagged_ids(services, track_ids):
    """Select explicit visible recordings, independently of review or recommendation status."""
    with services.db.read() as conn:
        identity = services._library_cache.catalogue(conn).identity
        selected = list(dict.fromkeys(identity.representative[tid] for tid in track_ids))
        return [
            tid
            for tid in selected
            if not services.db.genres.assignment(conn, identity.members(tid))
        ]
