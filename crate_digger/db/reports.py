import json
import sqlite3
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from crate_digger.db.base import BaseRepository
from crate_digger.db.utils import _cutoff_iso
from crate_digger.track_utils import (
    selector_from_tracklist_title,
)

if TYPE_CHECKING:
    pass


class ReportsRepository(BaseRepository):
    def save_report_snapshot(
        self,
        report_type: str,
        title: str,
        output_format: str,
        parameters: dict[str, object],
        payload: dict[str, object],
    ) -> int:
        generated_at = datetime.now(UTC).isoformat()
        with self.connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO report_snapshots (
                    report_type, title, output_format, parameters_json,
                    payload_json, generated_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    report_type,
                    title,
                    output_format,
                    json.dumps(parameters, sort_keys=True),
                    json.dumps(payload, sort_keys=True),
                    generated_at,
                ),
            )
            return int(cursor.lastrowid)

    def report_snapshot_rows(self, limit: int = 50) -> list[dict[str, object]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT id, report_type, title, output_format, parameters_json, generated_at
                FROM report_snapshots
                ORDER BY generated_at DESC, id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [
            {
                "id": row["id"],
                "report_type": row["report_type"],
                "title": row["title"],
                "output_format": row["output_format"],
                "parameters": json.loads(row["parameters_json"]),
                "generated_at": row["generated_at"],
            }
            for row in rows
        ]

    def report_snapshot(self, report_id: int) -> dict[str, object] | None:
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT id, report_type, title, output_format, parameters_json,
                       payload_json, generated_at
                FROM report_snapshots
                WHERE id = ?
                """,
                (report_id,),
            ).fetchone()
        if not row:
            return None
        return {
            "id": row["id"],
            "report_type": row["report_type"],
            "title": row["title"],
            "output_format": row["output_format"],
            "parameters": json.loads(row["parameters_json"]),
            "payload": json.loads(row["payload_json"]),
            "generated_at": row["generated_at"],
        }

    def source_summary(self, recent_days: int | None = None) -> dict[str, int]:
        cutoff = _cutoff_iso(recent_days)
        recent_filter = "WHERE discovered_at >= ?" if cutoff else ""
        params: tuple[object, ...] = (cutoff,) if cutoff else ()
        with self.connect() as conn:
            row = conn.execute(
                f"""
                WITH scoped_discoveries_raw AS (
                    SELECT * FROM discoveries {recent_filter}
                ), scoped_discoveries AS (
                    SELECT *
                    FROM scoped_discoveries_raw
                    WHERE id IN (
                        SELECT MIN(id)
                        FROM scoped_discoveries_raw
                        GROUP BY candidate_id, source, source_url
                    )
                ), candidate_set_counts AS (
                    SELECT c.id, COUNT(DISTINCT d.source_url) AS set_count
                    FROM candidate_tracks c
                    JOIN scoped_discoveries d ON d.candidate_id = c.id
                    LEFT JOIN library_tracks l ON l.canonical_key = c.canonical_key
                    WHERE l.id IS NULL AND LOWER(TRIM(c.title)) != 'id'
                    GROUP BY c.id
                ), selectors AS (
                    SELECT DISTINCT
                        json_extract(context_json, '$.tracklist_title') AS tracklist_title
                    FROM scoped_discoveries
                    WHERE tracklist_title IS NOT NULL
                )
                SELECT
                    (SELECT COUNT(DISTINCT source_url) FROM scoped_discoveries) AS sets,
                    (SELECT COUNT(*) FROM scoped_discoveries) AS discoveries,
                    (
                        SELECT COUNT(DISTINCT candidate_id)
                        FROM scoped_discoveries d
                        JOIN candidate_tracks c ON c.id = d.candidate_id
                        WHERE LOWER(TRIM(c.title)) != 'id'
                    ) AS candidates,
                    (SELECT COUNT(*) FROM selectors) AS tracklist_titles,
                    (
                        SELECT SUM(CASE WHEN set_count >= 2 THEN 1 ELSE 0 END)
                        FROM candidate_set_counts
                    ) AS tracks_seen_in_2_plus_sets,
                    (
                        SELECT SUM(CASE WHEN set_count >= 3 THEN 1 ELSE 0 END)
                        FROM candidate_set_counts
                    ) AS tracks_seen_in_3_plus_sets,
                    (
                        SELECT SUM(CASE WHEN set_count >= 4 THEN 1 ELSE 0 END)
                        FROM candidate_set_counts
                    ) AS tracks_seen_in_4_plus_sets
                """,
                params,
            ).fetchone()
            return {key: value or 0 for key, value in dict(row).items()}

    def top_selector_rows(
        self, limit: int, recent_days: int | None = None
    ) -> list[dict[str, object]]:
        selectors: dict[str, dict[str, object]] = {}
        cutoff = _cutoff_iso(recent_days)
        recent_filter = "WHERE discovered_at >= ?" if cutoff else ""
        params: tuple[object, ...] = (cutoff,) if cutoff else ()
        with self.connect() as conn:
            rows = conn.execute(
                f"""
                SELECT source_url, context_json
                FROM discoveries
                {recent_filter}
                ORDER BY source_url, discovered_at
                """,
                params,
            ).fetchall()
        for row in rows:
            context = json.loads(row["context_json"])
            tracklist_title = context.get("tracklist_title") if isinstance(context, dict) else None
            selector = (
                selector_from_tracklist_title(str(tracklist_title)) if tracklist_title else None
            )
            if not selector:
                continue
            selector_row = selectors.setdefault(
                selector, {"selector": selector, "sets": set(), "discoveries": 0}
            )
            selector_row["sets"].add(row["source_url"])
            selector_row["discoveries"] = int(selector_row["discoveries"]) + 1
        output = [
            {
                "selector": str(row["selector"]),
                "sets": len(row["sets"]),
                "discoveries": int(row["discoveries"]),
            }
            for row in selectors.values()
        ]
        return sorted(
            output,
            key=lambda row: (-int(row["sets"]), -int(row["discoveries"]), str(row["selector"])),
        )[:limit]

    def curation_context(
        self,
        top_trends: int = 30,
        top_selectors: int = 25,
        top_artists: int = 50,
        top_played_tracks: int = 25,
        recent_examples: int = 10,
        discovery_recent_days: int | None = 120,
        examples_recent_days: int | None = 180,
    ) -> dict[str, object]:
        trend_rows = []
        for row in self.db.candidates.trend_rows(top_trends, recent_days=discovery_recent_days):
            signal = self.db.candidates.candidate_signal(
                row["id"], row["title"], recent_days=discovery_recent_days
            )
            trend_rows.append(
                {
                    "artist": row["artist"],
                    "title": row["title"],
                    "sets": row["sets"],
                    "discoveries": row["discoveries"],
                    "selectors": signal["selectors"],
                    "matched_remixers": signal["matched_remixers"],
                }
            )

        recent_obsessions = []
        for cand_id in self.db.feedback.recent_feedback_candidates(10, direction=1):
            cand_rows = self.db.candidates.candidate_rows_by_ids([cand_id])
            if cand_rows:
                recent_obsessions.append(f"{cand_rows[0]['artist']} - {cand_rows[0]['title']}")

        recent_vetoes = []
        for cand_id in self.db.feedback.recent_feedback_candidates(10, direction=-1):
            cand_rows = self.db.candidates.candidate_rows_by_ids([cand_id])
            if cand_rows:
                recent_vetoes.append(f"{cand_rows[0]['artist']} - {cand_rows[0]['title']}")

        reviewed = self.db.candidates.reviewed_candidates(max(recent_examples * 4, 20))
        review_cutoff = _cutoff_iso(examples_recent_days)
        if review_cutoff:
            reviewed = [row for row in reviewed if str(row["feedback_created_at"]) >= review_cutoff]
        positive_reviews = [row for row in reviewed if row["review_state"] == "positive"]
        negative_reviews = [row for row in reviewed if row["review_state"] == "negative"]

        return {
            "source_summary": self.source_summary(recent_days=discovery_recent_days),
            "windowing": {
                "discovery_recent_days": discovery_recent_days,
                "examples_recent_days": examples_recent_days,
                "collection_profile": "recent rekordbox window with a small lifetime prior",
            },
            "recent_obsessions": recent_obsessions,
            "recent_vetoes": recent_vetoes,
            "selector_coverage_diagnostics": {
                "quality_signal": False,
                "description": "Observed source coverage only; never selector trust or preference.",
                "rows": self.top_selector_rows(top_selectors, recent_days=discovery_recent_days),
            },
            "top_trends": trend_rows,
            "collection_profile": {
                "top_artists": self.db.library.top_affinity_artist_rows(top_artists),
                "top_played_tracks": self.db.library.top_played_track_rows(top_played_tracks),
            },
            "recent_examples": {
                "approved": [self._example_row(row) for row in positive_reviews[:recent_examples]],
                "rejected": [self._example_row(row) for row in negative_reviews[:recent_examples]],
            },
            "guidance": {
                "stable_prefix": True,
                "cache_note": (
                    "This context is deterministic and reused for every candidate in a run."
                ),
            },
        }

    @staticmethod
    def _example_row(row: sqlite3.Row) -> dict[str, object]:
        return {
            "artist": row["artist"],
            "title": row["title"],
            "score": row["score"],
            "reason": row["reason"],
        }
