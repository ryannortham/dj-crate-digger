import json
from datetime import UTC, datetime

from crate_digger.db.base import BaseRepository


class FeedbackRepository(BaseRepository):
    STATES = {"positive", "negative", "dismissed", "auto_expired", "pending"}
    RELATED_FEEDBACK_CAP = 10

    @classmethod
    def _bounded_related_feedback(cls, value: object) -> int:
        return max(
            -cls.RELATED_FEEDBACK_CAP,
            min(cls.RELATED_FEEDBACK_CAP, int(str(value or 0))),
        )

    def set_review(self, candidate_id: int, state: str, source: str = "user") -> dict[str, object]:
        if state not in self.STATES:
            raise ValueError(f"Unsupported review state: {state}")
        now = datetime.now(UTC).isoformat()
        with self.connect() as conn:
            if not conn.execute(
                "SELECT 1 FROM candidate_tracks WHERE id = ?", (candidate_id,)
            ).fetchone():
                raise ValueError("Candidate not found")
            exposure = conn.execute(
                """
                SELECT component_snapshot_json
                FROM recommendation_exposures re
                JOIN curation_cohorts cc ON cc.id = re.cohort_id
                WHERE re.candidate_id = ?
                  AND re.displayed_at IS NOT NULL
                  AND re.displayed_at <= ?
                  AND cc.shadow = 0
                ORDER BY re.displayed_at DESC, re.id DESC
                LIMIT 1
                """,
                (candidate_id, now),
            ).fetchone()
            evidence_snapshot = (
                exposure["component_snapshot_json"]
                if exposure
                else json.dumps({"availability": "not-exposed"})
            )
            cursor = conn.execute(
                """
                INSERT INTO candidate_review_events (
                    candidate_id, state, source, created_at, evidence_snapshot_json
                )
                VALUES (?, ?, ?, ?, ?)
                """,
                (candidate_id, state, source, now, evidence_snapshot),
            )
            event_id = int(cursor.lastrowid or 0)
            conn.execute(
                """
                INSERT INTO candidate_reviews (candidate_id, state, source, updated_at, event_id)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(candidate_id) DO UPDATE SET
                    state=excluded.state,
                    source=excluded.source,
                    updated_at=excluded.updated_at,
                    event_id=excluded.event_id
                """,
                (candidate_id, state, source, now, event_id),
            )
            self.db.evidence.rebuild_projections(conn, projected_at=now)
            self.db.recommendations.link_outcome(
                conn,
                candidate_id,
                state,
                f"review:{event_id}",
                now,
            )
        return {
            "candidate_id": candidate_id,
            "state": state,
            "source": source,
            "updated_at": now,
            "event_id": event_id,
        }

    def record_feedback(self, candidate_id: int, direction: int, source: str = "user") -> None:
        state = (
            "auto_expired"
            if source == "auto"
            else "positive"
            if direction > 0
            else "negative"
            if direction < 0
            else "dismissed"
        )
        self.set_review(candidate_id, state, source=source)

    def clear_feedback(self, candidate_id: int) -> None:
        self.set_review(candidate_id, "pending")

    def get_candidate_feedback(self, candidate_id: int) -> int:
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT CASE state WHEN 'positive' THEN 1 WHEN 'negative' THEN -1 ELSE 0 END AS net
                FROM candidate_reviews WHERE candidate_id = ?
                """,
                (candidate_id,),
            ).fetchone()
            return row["net"] if row and row["net"] is not None else 0

    def get_candidate_producer_feedback(self, candidate_id: int) -> int:
        """Aggregate current reviews once per related track across shared producers."""
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT SUM(
                    CASE r.state WHEN 'positive' THEN 1 WHEN 'negative' THEN -1 ELSE 0 END
                ) AS net
                FROM candidate_reviews r
                WHERE EXISTS (
                    SELECT 1
                    FROM candidate_producer_credits target
                    JOIN candidate_producer_credits related
                      ON related.entity_id = target.entity_id
                    WHERE target.candidate_id = ?
                      AND related.candidate_id = r.candidate_id
                )
                """,
                (candidate_id,),
            ).fetchone()
        return self._bounded_related_feedback(row["net"] if row else 0)

    def get_candidate_selector_feedback(self, candidate_id: int) -> int:
        """Aggregate current reviews once per related track across shared selectors."""
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT SUM(
                    CASE r.state WHEN 'positive' THEN 1 WHEN 'negative' THEN -1 ELSE 0 END
                ) AS net
                FROM candidate_reviews r
                WHERE EXISTS (
                    SELECT 1
                    FROM candidate_evidence target_evidence
                    JOIN source_selectors target_selector
                      ON target_selector.source_set_id = target_evidence.source_set_id
                    JOIN source_selectors related_selector
                      ON related_selector.entity_id = target_selector.entity_id
                    JOIN candidate_evidence related_evidence
                      ON related_evidence.source_set_id = related_selector.source_set_id
                    WHERE target_evidence.candidate_id = ?
                      AND related_evidence.candidate_id = r.candidate_id
                )
                """,
                (candidate_id,),
            ).fetchone()
        return self._bounded_related_feedback(row["net"] if row else 0)

    def candidate_feedback_evidence(self, candidate_id: int) -> list[dict[str, object]]:
        """Return timestamped direct and related outcomes used by alignment scoring."""
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT DISTINCT cre.id, cre.candidate_id, cre.state, cre.created_at,
                       CASE
                           WHEN cre.candidate_id = ? THEN 'track'
                           WHEN EXISTS (
                               SELECT 1
                               FROM candidate_producer_credits target
                               JOIN candidate_producer_credits related
                                 ON related.entity_id = target.entity_id
                               WHERE target.candidate_id = ?
                                 AND related.candidate_id = cre.candidate_id
                           ) THEN 'producer'
                           ELSE 'selector'
                       END AS relation
                FROM candidate_review_events cre
                WHERE cre.state IN ('positive', 'negative', 'dismissed')
                  AND (
                      cre.candidate_id = ?
                      OR EXISTS (
                          SELECT 1
                          FROM candidate_producer_credits target
                          JOIN candidate_producer_credits related
                            ON related.entity_id = target.entity_id
                          WHERE target.candidate_id = ?
                            AND related.candidate_id = cre.candidate_id
                      )
                      OR EXISTS (
                          SELECT 1
                          FROM candidate_evidence target_evidence
                          JOIN source_selectors target_selector
                            ON target_selector.source_set_id = target_evidence.source_set_id
                          JOIN source_selectors related_selector
                            ON related_selector.entity_id = target_selector.entity_id
                          JOIN candidate_evidence related_evidence
                            ON related_evidence.source_set_id = related_selector.source_set_id
                          WHERE target_evidence.candidate_id = ?
                            AND related_evidence.candidate_id = cre.candidate_id
                      )
                  )
                ORDER BY cre.created_at, cre.id
                """,
                (candidate_id, candidate_id, candidate_id, candidate_id, candidate_id),
            ).fetchall()
        return [
            {
                "evidence_id": f"feedback:{row['id']}",
                "event_id": int(row["id"]),
                "candidate_id": int(row["candidate_id"]),
                "relation": str(row["relation"]),
                "outcome": str(row["state"]),
                "occurred_at": str(row["created_at"]),
            }
            for row in rows
        ]

    def get_entity_producer_feedback(self, entity_id: int) -> int:
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT SUM(CASE r.state WHEN 'positive' THEN 1 WHEN 'negative' THEN -1 ELSE 0 END) AS net
                FROM candidate_reviews r
                JOIN candidate_producer_credits cpc ON r.candidate_id = cpc.candidate_id
                WHERE cpc.entity_id = ?
                """,
                (entity_id,),
            ).fetchone()
            return row["net"] if row and row["net"] is not None else 0

    def get_entity_selector_feedback(self, entity_id: int) -> int:
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT SUM(CASE r.state WHEN 'positive' THEN 1 WHEN 'negative' THEN -1 ELSE 0 END) AS net
                FROM candidate_reviews r
                JOIN candidate_evidence ce ON r.candidate_id = ce.candidate_id
                JOIN source_selectors ss ON ce.source_set_id = ss.source_set_id
                WHERE ss.entity_id = ?
                """,
                (entity_id,),
            ).fetchone()
            return row["net"] if row and row["net"] is not None else 0

    def recent_feedback_candidates(self, limit: int = 20, direction: int = 1) -> list[int]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT candidate_id
                FROM candidate_reviews
                WHERE state = ?
                ORDER BY updated_at DESC
                LIMIT ?
                """,
                ("positive" if direction > 0 else "negative", limit),
            ).fetchall()
            return [row["candidate_id"] for row in rows]
