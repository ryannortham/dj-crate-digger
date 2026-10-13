import json
from datetime import UTC, datetime

from crate_digger.db.base import BaseRepository
from crate_digger.taste import DiscoveryPlanSource, TasteIntentV2


class DiscoveryPlansRepository(BaseRepository):
    def create(
        self,
        profile: dict[str, int],
        effects: dict[str, object],
        settings: dict[str, object],
        sources: list[DiscoveryPlanSource],
        cooled_down_sources: int,
        taste_intent: TasteIntentV2,
        diagnostics: dict[str, object] | None = None,
    ) -> dict[str, object]:
        now = datetime.now(UTC).isoformat()
        diagnostics = diagnostics or {}
        with self.connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO discovery_plans (
                    source, status, profile_json, effects_json, settings_json,
                    taste_intent_json, taste_intent_hash, planning_diagnostics_json,
                    cooled_down_sources, created_at
                ) VALUES ('1001tracklists', 'ready', ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    json.dumps(profile, sort_keys=True),
                    json.dumps(effects, sort_keys=True),
                    json.dumps(settings, sort_keys=True),
                    taste_intent.canonical_json(),
                    taste_intent.canonical_hash,
                    json.dumps(diagnostics, sort_keys=True),
                    cooled_down_sources,
                    now,
                ),
            )
            plan_id = int(cursor.lastrowid or 0)
            conn.executemany(
                """
                INSERT INTO discovery_plan_sources (
                    plan_id, position, name, canonical_name, role, kind,
                    evidence_kind, evidence_state, evidence_json, score, reason
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        plan_id,
                        position,
                        source.name,
                        source.canonical_name,
                        source.role,
                        source.kind,
                        source.evidence_kind,
                        source.evidence_state,
                        json.dumps(source.evidence, sort_keys=True),
                        source.score,
                        source.reason,
                    )
                    for position, source in enumerate(sources)
                ],
            )
        plan = self.get(plan_id)
        if plan is None:  # pragma: no cover - defensive
            raise RuntimeError("Discovery plan was not created")
        return plan

    @staticmethod
    def preview(
        profile: dict[str, int],
        effects: dict[str, object],
        settings: dict[str, object],
        sources: list[DiscoveryPlanSource],
        cooled_down_sources: int,
        taste_intent: TasteIntentV2,
        diagnostics: dict[str, object] | None = None,
    ) -> dict[str, object]:
        source_rows = [
            {
                "position": position,
                "name": source.name,
                "canonical_name": source.canonical_name,
                "role": source.role,
                "kind": source.kind,
                "evidence_kind": source.evidence_kind,
                "evidence_state": source.evidence_state,
                "evidence": source.evidence,
                "score": source.score,
                "reason": source.reason,
            }
            for position, source in enumerate(sources)
        ]
        return {
            "persisted": False,
            "profile": profile,
            "effects": effects,
            "settings": settings,
            "taste_intent": taste_intent.model_dump(mode="json"),
            "taste_intent_hash": taste_intent.canonical_hash,
            "planning_diagnostics": diagnostics or {},
            "cooled_down_sources": cooled_down_sources,
            "sources": source_rows,
            "primary_sources": [source for source in source_rows if source["kind"] == "primary"],
            "backfill_sources": [source for source in source_rows if source["kind"] == "backfill"],
        }

    def get(self, plan_id: int) -> dict[str, object] | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM discovery_plans WHERE id = ?", (plan_id,)).fetchone()
            if not row:
                return None
            sources = [
                dict(source)
                for source in conn.execute(
                    """
                    SELECT position, name, canonical_name, role, kind,
                            evidence_kind, evidence_state, evidence_json, score, reason
                    FROM discovery_plan_sources
                    WHERE plan_id = ?
                    ORDER BY position
                    """,
                    (plan_id,),
                )
            ]
        for source in sources:
            source["evidence"] = json.loads(str(source.pop("evidence_json")))
        plan = dict(row)
        plan["profile"] = json.loads(plan.pop("profile_json"))
        plan["effects"] = json.loads(plan.pop("effects_json"))
        plan["settings"] = json.loads(plan.pop("settings_json"))
        raw_intent = plan.pop("taste_intent_json", None)
        plan["taste_intent"] = json.loads(raw_intent) if raw_intent else None
        plan["planning_diagnostics"] = json.loads(
            plan.pop("planning_diagnostics_json", "{}") or "{}"
        )
        plan["sources"] = sources
        plan["primary_sources"] = [source for source in sources if source["kind"] == "primary"]
        plan["backfill_sources"] = [source for source in sources if source["kind"] == "backfill"]
        return plan

    def completed_source_appearances(
        self,
        *,
        window: int,
    ) -> dict[tuple[str, str], int]:
        """Count role-specific source use in the most recent completed digs only."""
        with self.connect() as conn:
            rows = conn.execute(
                """
                WITH recent_completed AS (
                    SELECT id
                    FROM discovery_plans
                    WHERE status = 'completed' AND started_at IS NOT NULL
                    ORDER BY finished_at DESC, id DESC
                    LIMIT ?
                )
                SELECT dps.canonical_name, dps.role, COUNT(*) AS appearances
                FROM discovery_plan_sources dps
                JOIN recent_completed rp ON rp.id = dps.plan_id
                GROUP BY dps.canonical_name, dps.role
                """,
                (window,),
            ).fetchall()
        return {
            (str(row["canonical_name"]), str(row["role"])): int(row["appearances"]) for row in rows
        }

    def start_run(self, plan_id: int) -> int:
        now = datetime.now(UTC).isoformat()
        with self.connect() as conn:
            plan = conn.execute(
                "SELECT status FROM discovery_plans WHERE id = ?", (plan_id,)
            ).fetchone()
            if not plan:
                raise ValueError("Discovery plan not found")
            if plan["status"] != "ready":
                raise ValueError("Discovery plan has already been started")
            cursor = conn.execute(
                "INSERT INTO runs (command, started_at, status) VALUES ('dig', ?, 'running')",
                (now,),
            )
            run_id = int(cursor.lastrowid or 0)
            conn.execute(
                """
                UPDATE discovery_plans
                SET status = 'running', run_id = ?, started_at = ?
                WHERE id = ?
                """,
                (run_id, now, plan_id),
            )
        return run_id

    def finish_run(self, plan_id: int, run_id: int, status: str, message: str = "") -> None:
        now = datetime.now(UTC).isoformat()
        plan_status = "completed" if status == "completed_with_warnings" else status
        with self.connect() as conn:
            conn.execute(
                "UPDATE runs SET finished_at = ?, status = ?, message = ? WHERE id = ?",
                (now, status, message, run_id),
            )
            conn.execute(
                """
                UPDATE discovery_plans
                SET status = ?, finished_at = ?
                WHERE id = ? AND run_id = ?
                """,
                (plan_status, now, plan_id, run_id),
            )
