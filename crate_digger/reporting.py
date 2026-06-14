from typing import Any

from crate_digger.db import Database


def _row_value(row: Any, key: str) -> Any:
    # Just a small helper since rows are sqlite3.Row or dicts
    try:
        return row[key]
    except (KeyError, IndexError):
        return None


def investigation_why(score: Any, sets: int, selectors: str, affinity: str, reason: str) -> str:
    parts: list[str] = []
    if score is not None:
        parts.append(f"Approved {score}")
    if sets:
        parts.append(f"{sets} sets")
    if affinity:
        parts.append(f"affinity: {affinity}")
    if selectors:
        parts.append(f"selectors: {selectors}")
    return "; ".join(parts)


def investigation_row(
    row: Any, signal: dict[str, object], decision: str, details: bool
) -> dict[str, Any]:
    score = _row_value(row, "score")
    sets = int(signal["set_count"])  # type: ignore
    selectors = signal["selectors"]
    reason = _row_value(row, "reason") or ""
    why = investigation_why(
        score,
        sets,
        selectors,
        str(signal["matched_remixers_summary"]),
        reason,  # type: ignore
    )
    output = {
        "rank": 0,
        "candidate_id": row["id"],
        "score": score,
        "sets": sets,
        "artist": row["artist"],
        "title": row["title"],
        "why": why,
        "decision": decision,
        "selectors": selectors,
        "album_art_url": _row_value(row, "album_art_url"),
        "tidal_track_id": _row_value(row, "tidal_track_id"),
        "tracklists": signal["tracklists"],
    }
    tidal_url = _row_value(row, "tidal_url")
    tidal_artist = _row_value(row, "tidal_artist")
    tidal_title = _row_value(row, "tidal_title")
    tidal_match = " - ".join(str(part) for part in [tidal_artist, tidal_title] if part)
    tidal_match_score = _row_value(row, "tidal_match_score")
    if details:
        output.update(
            {
                "canonical_key": row["canonical_key"],
                "tidal_url": tidal_url,
                "tidal_match": tidal_match,
                "tidal_match_score": tidal_match_score,
                "selectors": selectors,
                "affinity": signal["matched_remixers_summary"],
                "genres": signal["genres_summary"],
                "reason": reason,
            }
        )
    return output


def investigation_rows(
    db: Database, cfg: Any, limit: int, details: bool = False
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    approved_rows = db.candidates.candidate_report_rows(
        "approved",
        limit,
        recent_days=cfg.curation.discovery_recent_days,
        suppress_reported_days=cfg.reports.suppress_recently_reported_days,
    )
    for row in approved_rows:
        signal = db.candidates.candidate_signal(
            row["id"], row["title"], recent_days=cfg.curation.discovery_recent_days
        )
        rows.append(investigation_row(row, signal, "approved", details))
    if len(rows) < limit:
        pending_rows = db.candidates.unevaluated_candidates(
            limit - len(rows),
            recent_days=cfg.curation.discovery_recent_days,
            suppress_reported_days=cfg.reports.suppress_recently_reported_days,
        )
        for row in pending_rows:
            signal = db.candidates.candidate_signal(
                row["id"], row["title"], recent_days=cfg.curation.discovery_recent_days
            )
            rows.append(investigation_row(row, signal, "pending", details))
    for index, row in enumerate(rows[:limit], start=1):
        row["rank"] = index
    return rows[:limit]


def candidate_report_rows(
    db: Database,
    cfg: Any,
    status: str,
    limit: int,
    output_format: str,
    details: bool,
    include_reported: bool = False,
) -> list[dict[str, Any]]:
    import typer

    try:
        source_rows = (
            db.candidates.candidate_report_rows(status, limit, recent_days=cfg.curation.discovery_recent_days)
            if status != "pending"
            else db.candidates.unevaluated_candidates(
                limit,
                recent_days=cfg.curation.discovery_recent_days,
                suppress_reported_days=(
                    None if include_reported else cfg.reports.suppress_recently_reported_days
                ),
            )
        )
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error
    rows = []
    for index, row in enumerate(source_rows, start=1):
        signal = db.candidates.candidate_signal(
            row["id"], row["title"], recent_days=cfg.curation.discovery_recent_days
        )
        decision = "pending"
        approved = _row_value(row, "approved")
        if approved is not None:
            decision = "approved" if approved else "rejected"
        tidal_url = _row_value(row, "tidal_url")
        tidal_artist = _row_value(row, "tidal_artist")
        tidal_title = _row_value(row, "tidal_title")
        tidal_match = " - ".join(str(p) for p in [tidal_artist, tidal_title] if p)
        tidal_match_score = _row_value(row, "tidal_match_score")
        detail_row = {
            "rank": index,
            "canonical_key": row["canonical_key"],
            "decision": decision,
            "score": _row_value(row, "score"),
            "sets": signal["set_count"],
            "discoveries": _row_value(row, "discoveries") or row["discovery_count"],
            "tidal_url": tidal_url,
            "tidal_match": tidal_match,
            "tidal_match_score": tidal_match_score,
            "selectors": signal["selectors_summary"],
            "affinity": signal["matched_remixers_summary"],
            "artist": row["artist"],
            "title": row["title"],
            "reason": _row_value(row, "reason"),
            "tracklists": signal["tracklists"],
            "genres": signal["genres_summary"],
            "album_art_url": _row_value(row, "album_art_url"),
        }
        if output_format == "table" and not details:
            detail_row = {
                "rank": detail_row["rank"],
                "score": detail_row["score"],
                "sets": detail_row["sets"],
                "artist": detail_row["artist"],
                "title": detail_row["title"],
                "tidal_url": detail_row["tidal_url"],
                "selectors": detail_row["selectors"],
                "affinity": detail_row["affinity"],
            }
        rows.append(detail_row)
    return rows

def report_caption(cfg: Any) -> str:
    return f"Window: last {cfg.curation.discovery_recent_days} discovery days"
