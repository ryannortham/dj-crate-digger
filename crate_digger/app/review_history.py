"""Factual verdict history, independent of recommendation lists."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from crate_digger.app.reads import page
from crate_digger.ranking.corpus import Corpus

if TYPE_CHECKING:
    from crate_digger.app.services import Services


def history(
    services: Services,
    track_id: int | None = None,
    month: str | None = None,
    verdict: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict:
    page([], limit, offset)
    if month is not None and not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", month):
        raise ValueError("month must be YYYY-MM")
    if verdict not in (None, "up", "down", "dismiss", "clear"):
        raise ValueError("verdict must be up, down, dismiss or clear")
    clauses, params = [], []
    for column, value in (
        ("h.track_id", track_id),
        ("substr(h.reviewed_at, 1, 7)", month),
        ("h.verdict", verdict),
    ):
        if value is not None:
            clauses.append(f"{column} = ?")
            params.append(value)
    where = "WHERE " + " AND ".join(clauses) if clauses else ""
    with services.db.connect() as conn:
        if track_id is not None and services.db.tracks.get(conn, track_id) is None:
            raise KeyError(f"No track {track_id}")
        rows = [
            dict(r)
            for r in conn.execute(
                "SELECT h.*, t.artist, t.title, r.verdict AS current_verdict FROM review_history h "  # noqa: S608 - Internal SQL identifiers and placeholders; values are bound separately.
                "JOIN tracks t ON t.id = h.track_id LEFT JOIN reviews r ON r.track_id = h.track_id "
                f"{where} ORDER BY h.reviewed_at DESC, h.id DESC",
                params,
            )
        ]
        corpus = Corpus(conn, services.db.settings.taste(conn))
        for row in rows:
            row["current_verdict"] = corpus.reviews.get(row["track_id"])
            row["identity"] = corpus.identity.describe(row["track_id"])
        months = [
            r[0]
            for r in conn.execute(
                "SELECT DISTINCT substr(reviewed_at, 1, 7) FROM review_history ORDER BY 1 DESC"
            )
        ]
    latest = {}
    for row in rows:
        latest.setdefault(row["track_id"], row)
    then = {v: 0 for v in ("up", "down", "dismiss", "clear")}
    current = {v: 0 for v in ("up", "down", "dismiss", "unreviewed")}
    for row in latest.values():
        then[row["verdict"]] += 1
        current[row["current_verdict"] or "unreviewed"] += 1
    return page(rows, limit, offset) | {"months": months, "summary": {"then": then, "now": current}}
