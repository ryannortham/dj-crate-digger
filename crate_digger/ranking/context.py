"""Deterministic, recording-level samples; full ownership and review data stay local."""

import json
from collections import Counter, defaultdict
from itertools import zip_longest


def prepare(snapshot, settings, render, excluded=()):
    """Fit examples inside both row budgets and a UTF-8 byte ceiling."""
    from crate_digger.judging.inputs import StructuredInput

    limits = settings
    while True:
        selected = bounded_snapshot(snapshot, limits, excluded)
        text = render(selected)
        size = (
            len((text.instructions + json.dumps(text.data, ensure_ascii=False)).encode())
            if isinstance(text, StructuredInput)
            else len(text.encode())
        )
        if size <= settings.context_max_bytes:
            return selected, text
        if limits.context_collection_examples <= 1 and limits.context_review_examples <= 2:
            raise ValueError(
                "Taste directions or a single example exceed the shared context byte budget."
            )
        limits = limits.model_copy(
            update={
                "context_collection_examples": max(1, limits.context_collection_examples // 2),
                "context_review_examples": max(2, limits.context_review_examples // 2),
            }
        )


def balanced_reviews(rows, limit):
    groups = [
        sorted(
            [r for r in rows if r.get("review") == verdict],
            key=lambda r: (r.get("reviewed_at") or "", r["track_id"]),
            reverse=True,
        )
        for verdict in ("up", "down")
    ]
    return [row for pair in zip_longest(*groups) for row in pair if row is not None][:limit]


def collection_examples(rows, limit):
    groups = defaultdict(list)
    for row in rows:
        groups[row.get("artist", str(row["track_id"]))].append(row)
    diverse = [
        row
        for batch in zip_longest(*(groups[k] for k in sorted(groups)))
        for row in batch
        if row is not None
    ]
    orders = [
        sorted(rows, key=lambda r: (-r.get("play_count", 0), r["track_id"])),
        sorted(rows, key=lambda r: (r.get("date_added") or "", r["track_id"]), reverse=True),
        sorted(rows, key=lambda r: (-max(r.get("ratings") or [0]), r["track_id"])),
        diverse,
    ]
    selected = {}
    for batch in zip_longest(*orders):
        for row in batch:
            if row is not None:
                selected.setdefault(row["track_id"], row)
                if len(selected) == limit:
                    return list(selected.values())
    return list(selected.values())


def bounded_snapshot(snapshot, settings, excluded=()):
    if not snapshot:
        return snapshot
    excluded = set(excluded)
    rows = [r for r in snapshot["recordings"] if not excluded.intersection(r["members"])]
    owned = [r for r in rows if r.get("owned") or r.get("copies")]
    reviews = balanced_reviews(rows, settings.context_review_examples)
    selected = {
        r["track_id"]: r for r in collection_examples(owned, settings.context_collection_examples)
    }
    review_ids = {r["track_id"] for r in reviews}
    for r in reviews:
        selected[r["track_id"]] = r
    # An owned example outside the review sample must not smuggle an extra review into input.
    selected = {
        tid: r if tid in review_ids else r | {"review": None} for tid, r in selected.items()
    }
    history = snapshot.get("history", [])
    sessions = sorted(
        {
            (r["collection"], r["library_id"], r["session_id"], r.get("played_on") or "")
            for r in history
        },
        key=lambda key: (key[3], key[:3]),
        reverse=True,
    )[: settings.context_history_sessions]
    session_ids = {key[:3] for key in sessions}
    retained_history = [
        r
        for r in history
        if r["track_id"] in selected
        and (r["collection"], r["library_id"], r["session_id"]) in session_ids
    ]
    changed = (
        len(selected) != len(rows)
        or len(reviews) != sum(r.get("review") in ("up", "down") for r in rows)
        or len(retained_history) != len(history)
    )
    result = snapshot | {"recordings": sorted(selected.values(), key=lambda r: r["track_id"])}
    if "history" in snapshot:
        result["history"] = retained_history
    if changed:
        result["sampling"] = {
            "recordings_available": len(rows),
            "recordings_selected": len(selected),
            "reviews_selected": len(reviews),
            "history_entries_available": len(history),
            "history_entries_selected": len(retained_history),
            "collection_genres": dict(
                Counter(
                    str(v)[:120] for r in owned for v in r.get("metadata", {}).get("genre", [])
                ).most_common(30)
            ),
        }
    return result
