import json
from datetime import UTC, datetime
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
    base_score = _row_value(row, "score")
    evaluated_at_str = _row_value(row, "evaluated_at")

    days_since_eval = 0
    if base_score is not None and evaluated_at_str:
        try:
            evaluated_at = datetime.fromisoformat(evaluated_at_str.replace("Z", "+00:00"))
            if not evaluated_at.tzinfo:
                evaluated_at = evaluated_at.replace(tzinfo=UTC)

            days_since_eval = (datetime.now(UTC) - evaluated_at).days
        except Exception:
            pass

    sets = int(signal["set_count"])  # type: ignore
    selectors = str(signal["selectors_summary"])
    reason = _row_value(row, "reason") or ""
    why = investigation_why(
        base_score,
        sets,
        selectors,
        str(signal["matched_remixers_summary"]),
        reason,  # type: ignore
    )
    scorecard = json.loads(_row_value(row, "scorecard_json") or "{}")
    recommendation = scorecard.get("recommendation")
    if recommendation and recommendation.get("policy_version") == ("evidence_grounded_scorer_v1"):
        recommendation = {
            **recommendation,
            "evidence": [
                {"evidence_id": evidence_id, **value}
                if isinstance(value, dict)
                else {"evidence_id": evidence_id, "value": value}
                for evidence_id, value in scorecard.get("evidence_registry", {}).items()
                if evidence_id in recommendation.get("evidence_ids", [])
            ],
        }
    elif recommendation:
        recommendation = {
            **recommendation,
            "components": {
                name: scorecard.get(name)
                for name in (
                    "collection_fit",
                    "selector_fit",
                    "circulation_quality",
                    "feedback_fit",
                    "uncertainty",
                )
                if scorecard.get(name) is not None
            },
            "penalties": scorecard.get("penalty_breakdown", {}),
            "evidence": [
                {"evidence_id": evidence_id, **value}
                if isinstance(value, dict)
                else {"evidence_id": evidence_id, "value": value}
                for evidence_id, value in scorecard.get("evidence_registry", {}).items()
            ],
        }
    output = {
        "rank": 0,
        "candidate_id": row["id"],
        "score": base_score,
        "base_score": base_score,
        "days_since_eval": days_since_eval,
        "sets": sets,
        "artist": row["artist"],
        "title": row["title"],
        "why": why,
        "decision": decision,
        "selectors": selectors,
        "album_art_url": _row_value(row, "album_art_url"),
        "tidal_track_id": _row_value(row, "tidal_track_id"),
        "soundcloud_track_id": _row_value(row, "soundcloud_track_id"),
        "soundcloud_account": _row_value(row, "soundcloud_account"),
        "tracklists": signal["tracklists"],
        "genre": _row_value(row, "genre"),
        "scorecard": scorecard,
        "recommendation": recommendation,
        "ordering_rationale": _row_value(row, "ordering_rationale") or "",
        "material_deviations": json.loads(_row_value(row, "material_deviations_json") or "[]"),
        "model_diagnostics": {
            "model_id": _row_value(row, "model_id"),
            "prompt_version": _row_value(row, "prompt_version"),
            "fallback": bool(_row_value(row, "fallback")),
        },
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


def reviewed_rows(
    db: Database,
    cfg: Any,
    limit: int,
    offset: int = 0,
    details: bool = False,
    artists_filter: list[str] | None = None,
    selectors_filter: list[str] | None = None,
    genres_filter: list[str] | None = None,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    source_rows = db.candidates.reviewed_candidates(
        limit,
        offset=offset,
        artists_filter=artists_filter,
        selectors_filter=selectors_filter,
        genres_filter=genres_filter,
    )
    for index, row in enumerate(source_rows, start=offset + 1):
        signal = db.candidates.candidate_signal(
            row["id"], row["title"], recent_days=cfg.curation.discovery_recent_days
        )
        investigation = investigation_row(row, signal, "reviewed", details)
        investigation["rank"] = index
        investigation["previous_decision"] = row["direction"]
        investigation["review_state"] = row["review_state"]
        investigation["feedback_created_at"] = row["feedback_created_at"]
        rows.append(investigation)
    return rows


def investigation_rows(
    db: Database,
    cfg: Any,
    limit: int,
    offset: int = 0,
    details: bool = False,
    status: str = "approved",
    artists_filter: list[str] | None = None,
    selectors_filter: list[str] | None = None,
    genres_filter: list[str] | None = None,
    run_id: int | None = None,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    if run_id is not None:
        if status != "approved":
            raise ValueError("Run reports support approved candidates only")
        source_rows = db.candidates.run_report_rows(run_id, limit)
    elif status != "pending":
        source_rows = db.candidates.candidate_report_rows(
            status,
            limit,
            offset=offset,
            recent_days=cfg.curation.discovery_recent_days,
            artists_filter=artists_filter,
            selectors_filter=selectors_filter,
            genres_filter=genres_filter,
        )
    else:
        source_rows = db.candidates.unevaluated_candidates(
            limit,
            recent_days=cfg.curation.discovery_recent_days,
        )
    for index, row in enumerate(source_rows, start=offset + 1):
        signal = db.candidates.candidate_signal(
            row["id"], row["title"], recent_days=cfg.curation.discovery_recent_days
        )
        investigation = investigation_row(row, signal, status, details)
        investigation["rank"] = _row_value(row, "cohort_rank") or index
        rows.append(investigation)
    return rows[:limit]


def candidate_report_rows(
    db: Database,
    cfg: Any,
    status: str,
    limit: int,
    output_format: str,
    details: bool,
) -> list[dict[str, Any]]:
    import typer

    try:
        source_rows = (
            db.candidates.candidate_report_rows(
                status,
                limit,
                recent_days=cfg.curation.discovery_recent_days,
            )
            if status != "pending"
            else db.candidates.unevaluated_candidates(
                limit,
                recent_days=cfg.curation.discovery_recent_days,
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
