from datetime import UTC, datetime

from crate_digger.db.base import BaseRepository


class FeedbackRepository(BaseRepository):
    def record_feedback(self, candidate_id: int, direction: int, source: str = "user") -> None:
        now = datetime.now(UTC).isoformat()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO feedback_events (candidate_id, direction, source, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (candidate_id, direction, source, now),
            )

    def clear_feedback(self, candidate_id: int) -> None:
        with self.connect() as conn:
            conn.execute(
                "DELETE FROM feedback_events WHERE candidate_id = ?",
                (candidate_id,)
            )

    def get_candidate_feedback(self, candidate_id: int) -> int:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT SUM(direction) as net FROM feedback_events WHERE candidate_id = ?",
                (candidate_id,),
            ).fetchone()
            return row["net"] if row and row["net"] is not None else 0

    def get_entity_producer_feedback(self, entity_id: int) -> int:
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT SUM(f.direction) as net 
                FROM feedback_events f
                JOIN candidate_artists ca ON f.candidate_id = ca.candidate_id
                WHERE ca.entity_id = ?
                """,
                (entity_id,),
            ).fetchone()
            return row["net"] if row and row["net"] is not None else 0

    def get_entity_selector_feedback(self, entity_id: int) -> int:
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT SUM(f.direction) as net 
                FROM feedback_events f
                JOIN discoveries d ON f.candidate_id = d.candidate_id
                JOIN discovery_selectors ds ON d.id = ds.discovery_id
                WHERE ds.entity_id = ?
                """,
                (entity_id,),
            ).fetchone()
            return row["net"] if row and row["net"] is not None else 0

    def recent_feedback_candidates(self, limit: int = 20, direction: int = 1) -> list[int]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT candidate_id 
                FROM feedback_events 
                WHERE direction = ?
                ORDER BY created_at DESC 
                LIMIT ?
                """,
                (direction, limit),
            ).fetchall()
            return [row["candidate_id"] for row in rows]
