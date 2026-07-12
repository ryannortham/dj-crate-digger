import json
from datetime import UTC, datetime

from crate_digger.db.base import BaseRepository
from crate_digger.taste import DiscoveryPlanSource


class DiscoveryPlansRepository(BaseRepository):
    def create(
        self,
        profile: dict[str, int],
        effects: dict[str, object],
        settings: dict[str, object],
        sources: list[DiscoveryPlanSource],
        cooled_down_sources: int,
    ) -> dict[str, object]:
        now = datetime.now(UTC).isoformat()
        with self.connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO discovery_plans (
                    source, status, profile_json, effects_json, settings_json,
                    cooled_down_sources, created_at
                ) VALUES ('1001tracklists', 'ready', ?, ?, ?, ?, ?)
                """,
                (
                    json.dumps(profile, sort_keys=True),
                    json.dumps(effects, sort_keys=True),
                    json.dumps(settings, sort_keys=True),
                    cooled_down_sources,
                    now,
                ),
            )
            plan_id = int(cursor.lastrowid)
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
        plan["sources"] = sources
        plan["primary_sources"] = [source for source in sources if source["kind"] == "primary"]
        plan["backfill_sources"] = [source for source in sources if source["kind"] == "backfill"]
        return plan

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
            run_id = int(cursor.lastrowid)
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
                (status, now, plan_id, run_id),
            )
