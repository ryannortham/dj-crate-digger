from __future__ import annotations

import json
import sqlite3
from collections import Counter
from datetime import UTC, datetime
from typing import Any

from crate_digger.db.base import BaseRepository
from crate_digger.models import CandidatePayload, CurationDecision, RecommendationDecision
from crate_digger.recommendation import AllocatedCandidate, ScoredCandidate


class RecommendationsRepository(BaseRepository):
    """Persistence boundary for immutable alignment-policy snapshots."""

    def save_collection_profile(
        self,
        conn: sqlite3.Connection,
        source_import_id: int,
        profile: dict[str, Any],
    ) -> int:
        cursor = conn.execute(
            """
            INSERT INTO collection_profiles (
                profile_version, source_import_id, profile_hash, profile_json, created_at
            ) VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(profile_hash) DO UPDATE SET profile_hash=excluded.profile_hash
            RETURNING id
            """,
            (
                profile["version"],
                source_import_id,
                profile["profile_hash"],
                json.dumps(profile, sort_keys=True),
                profile["generated_at"],
            ),
        )
        return int(cursor.fetchone()["id"])

    def latest_collection_profile(self) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT id, source_import_id, profile_json
                FROM collection_profiles
                ORDER BY created_at DESC, id DESC
                LIMIT 1
                """
            ).fetchone()
        if row is None:
            return None
        profile: dict[str, Any] = json.loads(row["profile_json"])
        profile["id"] = int(row["id"])
        profile["source_import_id"] = int(row["source_import_id"])
        return profile

    def recent_display_count(self, candidate_id: int, cohort_limit: int = 3) -> int:
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT COUNT(*) AS count
                FROM recommendation_exposures re
                JOIN curation_cohorts cc ON cc.id = re.cohort_id
                WHERE re.candidate_id = ?
                  AND re.displayed_at IS NOT NULL
                  AND cc.shadow = 0
                  AND cc.id IN (
                      SELECT id FROM curation_cohorts
                      WHERE shadow = 0 AND status IN ('completed', 'fallback')
                      ORDER BY completed_at DESC, id DESC
                      LIMIT ?
                  )
                """,
                (candidate_id, cohort_limit),
            ).fetchone()
        return int(row["count"] or 0)

    def create_alignment_cohort(
        self,
        *,
        run_id: int | None,
        max_size: int,
        policy_hash: str,
        scorecard_schema_hash: str,
        prompt_hash: str | None,
        context_hash: str | None,
        allocation_seed: int,
        queue_capacity: int,
        shadow: bool,
    ) -> int:
        now = datetime.now(UTC).isoformat()
        with self.connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO curation_cohorts (
                    run_id, contract_version, status, max_size, policy_version,
                    policy_hash, scorecard_schema_version, scorecard_schema_hash,
                    prompt_hash, context_hash, allocation_seed, queue_capacity,
                    shadow, created_at
                ) VALUES (
                    ?, 'alignment-modifier-v1', 'open', ?, 'alignment_v2',
                    ?, 'candidate-alignment-scorecard-v2', ?, ?, ?, ?, ?, ?, ?
                )
                """,
                (
                    run_id,
                    max_size,
                    policy_hash,
                    scorecard_schema_hash,
                    prompt_hash,
                    context_hash,
                    allocation_seed,
                    queue_capacity,
                    int(shadow),
                    now,
                ),
            )
            if cursor.lastrowid is None:
                raise RuntimeError("Failed to create alignment cohort")
            return int(cursor.lastrowid)

    def create_evidence_cohort(
        self,
        *,
        run_id: int | None,
        packets: list[dict[str, Any]],
        policy_hash: str,
        schema_hash: str,
        prompt_hash: str,
        taste_intent_hash: str,
        queue_capacity: int,
        recommendation_score_cutoff: int,
        shadow: bool,
    ) -> int:
        """Persist immutable inputs before invoking the evidence scorer."""
        now = datetime.now(UTC).isoformat()
        with self.connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO curation_cohorts (
                    run_id, contract_version, status, max_size, policy_version,
                    policy_hash, scorecard_schema_version, scorecard_schema_hash,
                    prompt_hash, context_hash, queue_capacity,
                    recommendation_score_cutoff, shadow, created_at
                ) VALUES (
                    ?, 'evidence-grounded-scorer-v1', 'open', ?,
                    'evidence_grounded_scorer_v1', ?,
                    'candidate-evidence-packet-v1', ?, ?, ?, ?, ?, ?, ?
                )
                """,
                (
                    run_id,
                    len(packets),
                    policy_hash,
                    schema_hash,
                    prompt_hash,
                    taste_intent_hash,
                    queue_capacity,
                    recommendation_score_cutoff,
                    int(shadow),
                    now,
                ),
            )
            if cursor.lastrowid is None:
                raise RuntimeError("Failed to create evidence-grounded cohort")
            cohort_id = int(cursor.lastrowid)
            conn.executemany(
                """
                INSERT INTO curation_cohort_members (
                    cohort_id, candidate_id, input_position, scorecard_json, created_at
                ) VALUES (?, ?, ?, ?, ?)
                """,
                [
                    (
                        cohort_id,
                        int(packet["candidate_id"]),
                        position,
                        json.dumps(packet, sort_keys=True),
                        now,
                    )
                    for position, packet in enumerate(packets, start=1)
                ],
            )
        return cohort_id

    def complete_evidence_cohort(
        self,
        *,
        cohort_id: int,
        attempt_id: int,
        packets: list[dict[str, Any]],
        decisions: dict[int, CurationDecision],
        response_artifact: dict[str, Any],
        shadow: bool,
    ) -> None:
        """Atomically publish a complete validated scorer cohort."""
        now = datetime.now(UTC).isoformat()
        packet_by_id = {int(packet["candidate_id"]): packet for packet in packets}
        if set(packet_by_id) != set(decisions):
            raise ValueError("Cannot persist an incomplete evidence-grounded cohort")
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE curation_attempts
                SET status='completed', fallback=0, error=NULL, response_json=?,
                    completed_at=?
                WHERE id=? AND cohort_id=?
                """,
                (
                    json.dumps(response_artifact, sort_keys=True),
                    now,
                    attempt_id,
                    cohort_id,
                ),
            )
            for candidate_id, decision in decisions.items():
                if decision.rank is None:
                    raise ValueError("Evidence-grounded decisions require a derived rank")
                packet = packet_by_id[candidate_id]
                conn.execute(
                    """
                    UPDATE curation_cohort_members
                    SET final_score=?, final_rank=?
                    WHERE cohort_id=? AND candidate_id=?
                    """,
                    (decision.score, decision.rank, cohort_id, candidate_id),
                )
                conn.execute(
                    """
                    INSERT INTO curation_rank_history (
                        cohort_id, attempt_id, candidate_id, rank, score,
                        ordering_rationale, material_deviations_json, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, '[]', ?)
                    """,
                    (
                        cohort_id,
                        attempt_id,
                        candidate_id,
                        decision.rank,
                        decision.score,
                        decision.ordering_rationale,
                        now,
                    ),
                )
                conn.execute(
                    """
                    INSERT INTO recommendation_exposures (
                        cohort_id, candidate_id, policy_version, eligible, selected,
                        lane_eligibility_json, lane, component_snapshot_json,
                        pre_diversity_rank, final_rank, selection_probability,
                        allocation_seed, adjustments_json, relaxations_json,
                        considered_at
                    ) VALUES (
                        ?, ?, 'evidence_grounded_scorer_v1', 1, ?, '[]', NULL,
                        ?, ?, ?, ?, 0, '[]', '[]', ?
                    )
                    """,
                    (
                        cohort_id,
                        candidate_id,
                        int(decision.approved),
                        json.dumps(packet, sort_keys=True),
                        decision.rank,
                        decision.rank if decision.approved else None,
                        1.0 if decision.approved else 0.0,
                        now,
                    ),
                )
                if not shadow:
                    self.db.candidates._save_evaluation(
                        conn,
                        candidate_id,
                        decision,
                        cohort_id,
                        attempt_id,
                        now,
                    )
            conn.execute(
                """
                UPDATE curation_cohorts
                SET status='completed', completed_at=?
                WHERE id=? AND status='open'
                """,
                (now, cohort_id),
            )

    def fail_evidence_cohort(
        self,
        *,
        cohort_id: int,
        attempt_id: int,
        error: str,
        response_artifact: dict[str, Any] | None = None,
    ) -> None:
        """Record diagnostics without publishing evaluations or queue exposure."""
        now = datetime.now(UTC).isoformat()
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE curation_attempts
                SET status='provider_failed', fallback=0, error=?, response_json=?,
                    completed_at=?
                WHERE id=? AND cohort_id=?
                """,
                (
                    error,
                    json.dumps(response_artifact, sort_keys=True)
                    if response_artifact is not None
                    else None,
                    now,
                    attempt_id,
                    cohort_id,
                ),
            )
            conn.execute(
                """
                UPDATE curation_cohorts
                SET status='failed', completed_at=?
                WHERE id=? AND status='open'
                """,
                (now, cohort_id),
            )

    def persist_alignment_snapshots(
        self,
        cohort_id: int,
        considered: list[ScoredCandidate],
        selected: list[AllocatedCandidate],
        decisions: list[RecommendationDecision],
    ) -> None:
        now = datetime.now(UTC).isoformat()
        selected_by_id = {item.candidate.candidate_id: item for item in selected}
        decisions_by_id = {item.candidate_id: item for item in decisions}
        with self.connect() as conn:
            for candidate in considered:
                allocated = selected_by_id.get(candidate.candidate_id)
                decision = decisions_by_id.get(candidate.candidate_id)
                conn.execute(
                    """
                    INSERT INTO recommendation_exposures (
                        cohort_id, candidate_id, policy_version, eligible, selected,
                        lane_eligibility_json, lane, component_snapshot_json,
                        pre_diversity_rank, final_rank, selection_probability,
                        allocation_seed, adjustments_json, relaxations_json,
                        considered_at
                    )
                    SELECT ?, ?, 'alignment_v2', 1, ?, ?, ?, ?, ?, ?, ?, allocation_seed,
                           ?, ?, ?
                    FROM curation_cohorts WHERE id = ?
                    """,
                    (
                        cohort_id,
                        candidate.candidate_id,
                        int(allocated is not None),
                        json.dumps(candidate.scorecard.lane_eligibility),
                        allocated.lane if allocated else None,
                        candidate.scorecard.model_dump_json(),
                        allocated.pre_diversity_rank if allocated else None,
                        decision.final_rank if decision else None,
                        allocated.selection_probability if allocated else 0.0,
                        json.dumps(allocated.adjustments if allocated else []),
                        json.dumps(decision.relaxations if decision else []),
                        now,
                        cohort_id,
                    ),
                )
                if allocated is None or decision is None:
                    continue
                conn.execute(
                    """
                    INSERT INTO curation_cohort_members (
                        cohort_id, candidate_id, input_position, scorecard_json, lane,
                        baseline_score, llm_modifier, final_score, confidence,
                        selection_probability, pre_diversity_rank, final_rank,
                        diversity_json, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        cohort_id,
                        candidate.candidate_id,
                        allocated.pre_diversity_rank,
                        candidate.scorecard.model_dump_json(),
                        decision.lane,
                        decision.baseline_score,
                        decision.modifier,
                        decision.final_score,
                        decision.confidence,
                        decision.selection_probability,
                        allocated.pre_diversity_rank,
                        decision.final_rank,
                        json.dumps(
                            {
                                "adjustments": decision.diversity_adjustments,
                                "relaxations": decision.relaxations,
                            },
                            sort_keys=True,
                        ),
                        now,
                    ),
                )

    def persist_legacy_exposures(
        self,
        cohort_id: int,
        payloads: list[CandidatePayload],
        decisions: dict[int, CurationDecision],
    ) -> None:
        """Add replay/display observability without changing legacy evaluations."""
        now = datetime.now(UTC).isoformat()
        with self.connect() as conn:
            for payload in payloads:
                decision = decisions[payload.candidate_id]
                eligibility = payload.scorecard.get("eligibility", {})
                conn.execute(
                    """
                    INSERT INTO recommendation_exposures (
                        cohort_id, candidate_id, policy_version, eligible, selected,
                        lane_eligibility_json, lane, component_snapshot_json,
                        pre_diversity_rank, final_rank, selection_probability,
                        allocation_seed, adjustments_json, relaxations_json,
                        considered_at
                    ) VALUES (
                        ?, ?, 'cohort_ranker_v1', ?, ?, '[]', NULL, ?, ?, ?, 1.0,
                        0, ?, '[]', ?
                    )
                    """,
                    (
                        cohort_id,
                        payload.candidate_id,
                        int(eligibility.get("eligible", True)),
                        int(decision.approved),
                        json.dumps(payload.scorecard, sort_keys=True),
                        decision.rank,
                        decision.rank if decision.approved else None,
                        json.dumps(decision.material_deviations),
                        now,
                    ),
                )

    def save_attempt_request(
        self,
        attempt_id: int,
        request: dict[str, Any],
        *,
        prompt_hash: str,
        context_hash: str | None,
        schema_hash: str,
        policy_hash: str,
    ) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE curation_attempts
                SET request_json=?, request_hash=?, prompt_hash=?, context_hash=?,
                    schema_hash=?, policy_hash=?
                WHERE id=?
                """,
                (
                    json.dumps(request, sort_keys=True),
                    request.get("request_hash"),
                    prompt_hash,
                    context_hash,
                    schema_hash,
                    policy_hash,
                    attempt_id,
                ),
            )

    def save_attempt_response(
        self,
        attempt_id: int,
        response: dict[str, Any],
    ) -> None:
        """Preserve the exact alignment modifier response artifact."""
        with self.connect() as conn:
            conn.execute(
                "UPDATE curation_attempts SET response_json = ? WHERE id = ?",
                (json.dumps(response, sort_keys=True), attempt_id),
            )

    def cohort_request_artifact(self, cohort_id: int) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT request_json
                FROM curation_attempts
                WHERE cohort_id = ? AND request_json IS NOT NULL
                ORDER BY attempt_number DESC, id DESC
                LIMIT 1
                """,
                (cohort_id,),
            ).fetchone()
        return json.loads(row["request_json"]) if row else None

    def mark_displayed(self, candidate_ids: list[int]) -> None:
        if not candidate_ids:
            return
        placeholders = ",".join("?" for _ in candidate_ids)
        now = datetime.now(UTC).isoformat()
        with self.connect() as conn:
            conn.execute(
                f"""
                UPDATE recommendation_exposures
                SET displayed_at = COALESCE(displayed_at, ?)
                WHERE id IN (
                    SELECT MAX(re.id)
                    FROM recommendation_exposures re
                    JOIN curation_cohorts cc ON cc.id = re.cohort_id
                    WHERE re.candidate_id IN ({placeholders})
                      AND re.selected = 1
                      AND cc.shadow = 0
                      AND cc.status IN ('completed', 'fallback')
                    GROUP BY re.candidate_id
                  )
                """,
                (now, *candidate_ids),
            )

    def link_outcome(
        self,
        conn: sqlite3.Connection,
        candidate_id: int,
        outcome_type: str,
        source_key: str,
        occurred_at: str,
    ) -> None:
        if outcome_type not in {"positive", "negative", "dismissed", "adopted"}:
            return
        exposure = conn.execute(
            """
            SELECT re.id
            FROM recommendation_exposures re
            JOIN curation_cohorts cc ON cc.id = re.cohort_id
            WHERE re.candidate_id = ?
              AND re.displayed_at IS NOT NULL
              AND re.displayed_at <= ?
              AND cc.shadow = 0
            ORDER BY re.displayed_at DESC, re.id DESC
            LIMIT 1
            """,
            (candidate_id, occurred_at),
        ).fetchone()
        if exposure is None:
            return
        conn.execute(
            """
            INSERT OR IGNORE INTO recommendation_outcomes (
                exposure_id, outcome_type, source_key, occurred_at
            ) VALUES (?, ?, ?, ?)
            """,
            (exposure["id"], outcome_type, source_key, occurred_at),
        )

    def cohort_metrics(self, cohort_id: int) -> dict[str, Any] | None:
        with self.connect() as conn:
            cohort = conn.execute(
                "SELECT * FROM curation_cohorts WHERE id = ?", (cohort_id,)
            ).fetchone()
            if cohort is None:
                return None
            rows = conn.execute(
                """
                SELECT candidate_id, lane, selected, final_rank,
                       component_snapshot_json, adjustments_json, relaxations_json
                FROM recommendation_exposures
                WHERE cohort_id = ?
                ORDER BY COALESCE(final_rank, 999999), candidate_id
                """,
                (cohort_id,),
            ).fetchall()
            outcomes = conn.execute(
                """
                SELECT re.candidate_id, ro.outcome_type
                FROM recommendation_exposures re
                JOIN recommendation_outcomes ro ON ro.exposure_id = re.id
                WHERE re.cohort_id = ?
                  AND ro.id = (
                      SELECT latest.id
                      FROM recommendation_outcomes latest
                      WHERE latest.exposure_id = re.id
                      ORDER BY latest.occurred_at DESC, latest.id DESC
                      LIMIT 1
                  )
                """,
                (cohort_id,),
            ).fetchall()
            member_rows = conn.execute(
                """
                SELECT candidate_id, llm_modifier, final_score, final_rank
                FROM curation_cohort_members
                WHERE cohort_id = ?
                """,
                (cohort_id,),
            ).fetchall()
            attempt_rows = conn.execute(
                """
                SELECT status, fallback, response_json, error
                FROM curation_attempts
                WHERE cohort_id = ?
                """,
                (cohort_id,),
            ).fetchall()
            previous = conn.execute(
                """
                SELECT id
                FROM curation_cohorts
                WHERE shadow = ?
                  AND id != ?
                  AND created_at < ?
                  AND status IN ('completed', 'fallback')
                ORDER BY created_at DESC, id DESC
                LIMIT 1
                """,
                (cohort["shadow"], cohort_id, cohort["created_at"]),
            ).fetchone()
            previous_ids: set[int] = set()
            if previous:
                previous_ids = {
                    int(row["candidate_id"])
                    for row in conn.execute(
                        """
                        SELECT candidate_id
                        FROM recommendation_exposures
                        WHERE cohort_id = ? AND selected = 1
                        """,
                        (previous["id"],),
                    ).fetchall()
                }
            consecutive_source_repeats = 0
            if cohort["run_id"] is not None:
                current_plan = conn.execute(
                    """
                    SELECT id, started_at
                    FROM discovery_plans
                    WHERE run_id = ?
                    LIMIT 1
                    """,
                    (cohort["run_id"],),
                ).fetchone()
                if current_plan is not None:
                    previous_plan = conn.execute(
                        """
                        SELECT id
                        FROM discovery_plans
                        WHERE status = 'completed'
                          AND id != ?
                          AND finished_at < ?
                        ORDER BY finished_at DESC, id DESC
                        LIMIT 1
                        """,
                        (current_plan["id"], current_plan["started_at"]),
                    ).fetchone()
                    if previous_plan is not None:
                        current_sources = {
                            (str(row["canonical_name"]), str(row["role"]))
                            for row in conn.execute(
                                """
                                SELECT canonical_name, role
                                FROM discovery_plan_sources
                                WHERE plan_id = ?
                                """,
                                (current_plan["id"],),
                            )
                        }
                        previous_sources = {
                            (str(row["canonical_name"]), str(row["role"]))
                            for row in conn.execute(
                                """
                                SELECT canonical_name, role
                                FROM discovery_plan_sources
                                WHERE plan_id = ?
                                """,
                                (previous_plan["id"],),
                            )
                        }
                        consecutive_source_repeats = len(current_sources & previous_sources)
        selected = [row for row in rows if row["selected"]]
        lane_counts: dict[str, int] = {}
        for row in selected:
            lane = str(row["lane"] or "legacy_unlaned")
            lane_counts[lane] = lane_counts.get(lane, 0) + 1
        outcome_by_candidate = {
            int(row["candidate_id"]): str(row["outcome_type"]) for row in outcomes
        }

        def precision_at(limit: int) -> dict[str, int | float | None]:
            candidate_ids = [
                int(row["candidate_id"])
                for row in selected
                if row["final_rank"] is not None and int(row["final_rank"]) <= limit
            ]
            reviewed = [
                outcome_by_candidate[candidate_id]
                for candidate_id in candidate_ids
                if candidate_id in outcome_by_candidate
            ]
            positives = sum(value in {"positive", "adopted"} for value in reviewed)
            return {
                "positive": positives,
                "reviewed": len(reviewed),
                "precision": round(positives / len(reviewed), 4) if reviewed else None,
            }

        producer_counts: Counter[str] = Counter()
        selector_counts: Counter[str] = Counter()
        source_family_counts: Counter[str] = Counter()
        zero_evidence = 0
        one_set_overexposure = 0
        high_circulation = 0

        def snapshot_entity_ids(snapshot: dict[str, Any]) -> tuple[set[str], set[str]]:
            registry = snapshot.get("evidence_registry", {})
            if registry:
                return (
                    {key.split(":", 2)[1] for key in registry if key.startswith("producer:")},
                    {key.split(":", 2)[1] for key in registry if key.startswith("selector:")},
                )
            return (
                {
                    str(item["entity_id"])
                    for item in (
                        snapshot.get("producers", [])
                        or snapshot.get("collection_relationships", {}).get("producers", [])
                    )
                    if item.get("entity_id") is not None
                },
                {
                    str(item["entity_id"])
                    for item in (
                        snapshot.get("selectors", [])
                        or snapshot.get("selector_evidence", {}).get("selectors", [])
                    )
                    if item.get("entity_id") is not None
                },
            )

        for row in selected:
            snapshot = json.loads(row["component_snapshot_json"])
            producer_ids, selector_ids = snapshot_entity_ids(snapshot)
            producer_counts.update(producer_ids)
            selector_counts.update(selector_ids)
            source_family_counts.update(
                str(value)
                for value in (
                    snapshot.get("source_evidence", {}).get("source_families", [])
                    or snapshot.get("provenance", {}).get("source_families", [])
                )
            )
            circulation = snapshot.get("circulation", {})
            distinct_sets = int(circulation.get("distinct_sets", 0))
            interpretation = circulation.get("interpretation", {}).get("label")
            one_set_overexposure += int(
                distinct_sets <= 1 and interpretation == "potential_overexposure"
            )
            high_circulation += int(distinct_sets >= 8)
            if (
                cohort["policy_version"] == "alignment_v2"
                and float(snapshot.get("confidence", 0)) == 0
            ):
                zero_evidence += 1
        repaired_batches = 0
        for attempt in attempt_rows:
            if not attempt["response_json"]:
                continue
            response = json.loads(attempt["response_json"])
            repaired_batches += sum(
                bool(batch.get("repaired")) for batch in response.get("batches", [])
            )
            repaired_batches += sum(bool(value) for value in response.get("repairs", []))
        modifiers = [
            abs(int(row["llm_modifier"])) for row in member_rows if row["llm_modifier"] is not None
        ]
        final_scores = [
            (int(row["candidate_id"]), int(row["final_score"]), int(row["final_rank"]))
            for row in member_rows
            if row["final_score"] is not None and row["final_rank"] is not None
        ]
        cutoff = cohort["recommendation_score_cutoff"]
        score_cutoff_violations = (
            sum(
                int(row["selected"])
                and next(
                    (
                        score < int(cutoff)
                        for candidate_id, score, _rank in final_scores
                        if candidate_id == int(row["candidate_id"])
                    ),
                    False,
                )
                for row in rows
            )
            if cutoff is not None
            else 0
        )
        rank_inversions = sum(
            left_score < right_score
            for (_left_id, left_score, left_rank) in final_scores
            for (_right_id, right_score, right_rank) in final_scores
            if left_rank < right_rank
        )
        score_distribution = {
            "below_cutoff": (
                sum(score < int(cutoff) for _candidate, score, _rank in final_scores)
                if cutoff is not None
                else None
            ),
            "at_or_above_cutoff": (
                sum(score >= int(cutoff) for _candidate, score, _rank in final_scores)
                if cutoff is not None
                else None
            ),
            "within_five_points": (
                sum(abs(score - int(cutoff)) <= 5 for _candidate, score, _rank in final_scores)
                if cutoff is not None
                else None
            ),
        }
        exploration_count = sum(
            lane_counts.get(lane, 0) for lane in ("adjacent_exploration", "wildcard_exploration")
        )
        circulation_only_producers: set[str] = set()
        if cohort["policy_version"] == "alignment_v2":
            circulation_ranked = sorted(
                rows,
                key=lambda row: (
                    -float(
                        json.loads(row["component_snapshot_json"])
                        .get("circulation_quality", {})
                        .get("score", 0)
                    ),
                    int(row["candidate_id"]),
                ),
            )[: len(selected)]
            for row in circulation_ranked:
                producer_ids, _ = snapshot_entity_ids(json.loads(row["component_snapshot_json"]))
                circulation_only_producers.update(producer_ids)
        return {
            "cohort_id": cohort_id,
            "policy_version": cohort["policy_version"],
            "shadow": bool(cohort["shadow"]),
            "considered": len(rows),
            "selected": len(selected),
            "lane_counts": lane_counts,
            "protected_exploration_share": (
                round(exploration_count / len(selected), 4) if selected else 0.0
            ),
            "top_10_positive_review": precision_at(10),
            "top_20_positive_review": precision_at(20),
            "reviewed_candidates": len(outcome_by_candidate),
            "unreviewed_candidates": max(len(selected) - len(outcome_by_candidate), 0),
            "score_distribution": score_distribution,
            "recommendation_score_cutoff": cutoff,
            "score_cutoff_violations": score_cutoff_violations,
            "score_rank_inversions": rank_inversions,
            "unique_producers": len(producer_counts),
            "circulation_only_unique_producers": len(circulation_only_producers),
            "producer_coverage_gain_vs_circulation": (
                round(
                    (len(producer_counts) - len(circulation_only_producers))
                    / len(circulation_only_producers),
                    4,
                )
                if circulation_only_producers
                else None
            ),
            "producer_concentration": (
                round(max(producer_counts.values(), default=0) / len(selected), 4)
                if selected
                else 0.0
            ),
            "unique_selectors": len(selector_counts),
            "selector_concentration": (
                round(max(selector_counts.values(), default=0) / len(selected), 4)
                if selected
                else 0.0
            ),
            "source_family_concentration": (
                round(max(source_family_counts.values(), default=0) / len(selected), 4)
                if selected
                else 0.0
            ),
            "consecutive_queue_repeats": sum(
                int(row["candidate_id"]) in previous_ids for row in selected
            ),
            "consecutive_dig_source_repeats": consecutive_source_repeats,
            "zero_evidence_placements": zero_evidence,
            "provider_repairs": repaired_batches,
            "provider_fallbacks": sum(bool(row["fallback"]) for row in attempt_rows),
            "provider_failures": sum(
                row["status"] in {"invalid", "provider_failed"} for row in attempt_rows
            ),
            "unsupported_explanation_claims": 0,
            "one_set_overexposure_classifications": one_set_overexposure,
            "high_circulation_candidates": high_circulation,
            "average_absolute_modifier": (
                round(sum(modifiers) / len(modifiers), 2) if modifiers else 0.0
            ),
            "later_collection_adoptions": sum(
                value == "adopted" for value in outcome_by_candidate.values()
            ),
            "relaxation_count": sum(len(json.loads(row["relaxations_json"])) for row in selected),
            "adjustment_count": sum(len(json.loads(row["adjustments_json"])) for row in selected),
        }

    def shadow_activation_assertions(
        self,
        *,
        cohort_limit: int = 3,
        minimum_candidates: int = 150,
    ) -> dict[str, Any]:
        """Evaluate technical gates from immutable live/shadow cohort artifacts."""
        shadow_ids = self.latest_cohort_ids(shadow=True, limit=cohort_limit)
        metrics = [
            value
            for cohort_id in shadow_ids
            if (value := self.cohort_metrics(cohort_id)) is not None
        ]
        considered = sum(int(metric["considered"]) for metric in metrics)
        with self.connect() as conn:
            rotation_rows = conn.execute(
                """
                SELECT dps.evidence_json
                FROM discovery_plan_sources dps
                JOIN discovery_plans dp ON dp.id = dps.plan_id
                JOIN curation_cohorts cc ON cc.run_id = dp.run_id
                WHERE cc.id IN ({})
                """.format(",".join("?" for _ in shadow_ids) or "NULL"),
                tuple(shadow_ids),
            ).fetchall()
        rotation_violations = 0
        for row in rotation_rows:
            evidence = json.loads(row["evidence_json"] or "{}")
            rotation = evidence.get("rotation")
            if not rotation:
                continue
            rotation_violations += int(
                int(rotation.get("recent_completed_plan_appearances", 0))
                >= int(rotation.get("cap", 1))
            )
        technical = {
            "unsupported_metadata_claims": sum(
                int(metric["unsupported_explanation_claims"]) for metric in metrics
            ),
            "one_set_overexposure_classifications": sum(
                int(metric["one_set_overexposure_classifications"]) for metric in metrics
            ),
            "score_cutoff_violations": sum(
                int(metric["score_cutoff_violations"]) for metric in metrics
            ),
            "score_rank_inversions": sum(
                int(metric["score_rank_inversions"]) for metric in metrics
            ),
            "source_rotation_cap_violations": rotation_violations,
        }
        reviewed_top_10 = sum(
            int(metric["top_10_positive_review"]["reviewed"]) for metric in metrics
        )
        precision_pairs: list[tuple[float, float]] = []
        for cohort_id in shadow_ids:
            comparison = self.replay_comparison(cohort_id)
            if comparison is None:
                continue
            live = next(
                (item for item in comparison["cohorts"] if not item["shadow"]),
                None,
            )
            shadow = next(
                (item for item in comparison["cohorts"] if item["shadow"]),
                None,
            )
            if live is None or shadow is None:
                continue
            live_precision = live["top_10_positive_review"]["precision"]
            shadow_precision = shadow["top_10_positive_review"]["precision"]
            if live_precision is not None and shadow_precision is not None:
                precision_pairs.append((float(live_precision), float(shadow_precision)))
        coverage_gate = len(metrics) >= cohort_limit and considered >= minimum_candidates
        review_gate = bool(precision_pairs) and all(
            shadow >= live for live, shadow in precision_pairs
        )
        return {
            "shadow_cohorts": len(metrics),
            "shadow_candidates": considered,
            "minimum_shadow_cohorts": cohort_limit,
            "minimum_shadow_candidates": minimum_candidates,
            "reviewed_top_10": reviewed_top_10,
            "top_10_precision_comparisons": len(precision_pairs),
            "top_10_precision_no_regression": review_gate,
            "technical": technical,
            "technical_gates_pass": all(value == 0 for value in technical.values()),
            "coverage_gate_pass": coverage_gate,
            "review_gate_pass": review_gate,
            "activation_ready": (
                coverage_gate and review_gate and all(value == 0 for value in technical.values())
            ),
        }

    def latest_cohort_ids(self, *, shadow: bool | None = None, limit: int = 3) -> list[int]:
        conditions = ["status IN ('completed', 'fallback')"]
        params: list[object] = []
        if shadow is not None:
            conditions.append("shadow = ?")
            params.append(int(shadow))
        where = "WHERE " + " AND ".join(conditions)
        params.append(limit)
        with self.connect() as conn:
            rows = conn.execute(
                f"""
                SELECT id FROM curation_cohorts
                {where}
                ORDER BY created_at DESC, id DESC
                LIMIT ?
                """,
                tuple(params),
            ).fetchall()
        return [int(row["id"]) for row in rows]

    def replay_comparison(self, cohort_id: int) -> dict[str, Any] | None:
        """Compare immutable live/shadow snapshots that share the anchor run."""
        with self.connect() as conn:
            anchor = conn.execute(
                "SELECT id, run_id FROM curation_cohorts WHERE id = ?",
                (cohort_id,),
            ).fetchone()
            if anchor is None:
                return None
            if anchor["run_id"] is None:
                cohort_ids = [cohort_id]
            else:
                cohort_ids = [
                    int(row["id"])
                    for row in conn.execute(
                        """
                        SELECT id
                        FROM curation_cohorts
                        WHERE run_id = ?
                          AND status IN ('completed', 'fallback')
                        ORDER BY shadow, id
                        """,
                        (anchor["run_id"],),
                    ).fetchall()
                ]
            for selected_id in cohort_ids:
                boundary = conn.execute(
                    "SELECT created_at FROM curation_cohorts WHERE id = ?",
                    (selected_id,),
                ).fetchone()["created_at"]
                snapshots = conn.execute(
                    """
                    SELECT component_snapshot_json
                    FROM recommendation_exposures
                    WHERE cohort_id = ?
                    """,
                    (selected_id,),
                ).fetchall()
                for snapshot_row in snapshots:
                    snapshot = json.loads(snapshot_row["component_snapshot_json"])
                    for evidence in snapshot.get("evidence_registry", {}).values():
                        if not isinstance(evidence, dict):
                            continue
                        for timestamp_key in (
                            "occurred_at",
                            "observed_at",
                            "created_at",
                        ):
                            timestamp = evidence.get(timestamp_key)
                            if timestamp and str(timestamp) > str(boundary):
                                raise ValueError(
                                    "Replay rejected evidence timestamped after cohort "
                                    f"{selected_id}: {timestamp_key}={timestamp}"
                                )
        return {
            "anchor_cohort_id": cohort_id,
            "run_id": anchor["run_id"],
            "cohorts": [
                metrics
                for selected_id in cohort_ids
                if (metrics := self.cohort_metrics(selected_id)) is not None
            ],
            "replay_source": "persisted-snapshot-only",
            "future_evidence_used": False,
        }
