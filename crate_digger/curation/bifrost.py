from __future__ import annotations

import json
import os
from typing import Any

from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field

from crate_digger.config import LLMProviderConfig
from crate_digger.curation.prompts import SYSTEM_PROMPT
from crate_digger.models import CandidatePayload, CurationDecision


class CurationOutput(BaseModel):
    approved: bool
    score: int = Field(ge=0, le=100)
    reason: str
    tags: list[str] = Field(default_factory=list)
    risk_flags: list[str] = Field(default_factory=list)


class BatchCurationOutputItem(CurationOutput):
    candidate_id: int
    rank: int = Field(ge=1)
    ordering_rationale: str = ""
    material_deviations: list[str] = Field(default_factory=list)


class BatchCurationOutput(BaseModel):
    results: list[BatchCurationOutputItem]


class BatchRerankOutputItem(BaseModel):
    candidate_id: int
    rank: int = Field(ge=1)
    ordering_rationale: str


class BatchRerankOutput(BaseModel):
    results: list[BatchRerankOutputItem]


def normalise_batch_ranks(
    items: list[BatchCurationOutputItem],
) -> tuple[list[tuple[int, BatchCurationOutputItem]], bool]:
    """Return a deterministic contiguous order while preserving every model decision."""
    ranks = sorted(item.rank for item in items)
    repaired = ranks != list(range(1, len(items) + 1))
    ordered = sorted(items, key=lambda item: (item.rank, -item.score, item.candidate_id))
    return list(enumerate(ordered, start=1)), repaired


def build_rerank_summaries(
    candidates: list[CandidatePayload],
    decisions: dict[int, CurationDecision],
) -> list[dict[str, Any]]:
    """Build compact but preference-complete evidence for the global comparison pass."""
    summaries = []
    for candidate in candidates:
        decision = decisions[candidate.candidate_id]
        scorecard = candidate.scorecard
        selectors = [
            {
                "name": selector.get("name"),
                "state": selector.get("state"),
                "score": selector.get("score"),
                "preference": selector.get("preference", "default"),
                "availability": selector.get("availability"),
            }
            for selector in scorecard.get("selectors", [])
        ]
        producers = [
            {
                "name": producer.get("name"),
                "state": producer.get("state"),
                "score": producer.get("score"),
                "preference": producer.get("preference", "default"),
                "credit_roles": producer.get("candidate_credit_roles", []),
            }
            for producer in scorecard.get("producers", [])
        ]
        summaries.append(
            {
                "candidate_id": candidate.candidate_id,
                "artist": candidate.artist,
                "title": candidate.title,
                "approved": decision.approved,
                "score": decision.score,
                "reason": decision.reason,
                "chunk_ordering_rationale": decision.ordering_rationale,
                "fallback": decision.fallback,
                "selectors": selectors,
                "selector_preferences": scorecard.get("preferences", {}).get("selectors", {}),
                "producers": producers,
                "producer_preferences": scorecard.get("preferences", {}).get("producers", {}),
                "circulation": scorecard.get("circulation", {}),
                "exposure": scorecard.get("exposure", {}),
                "taste_profile": scorecard.get("taste_profile", {}),
            }
        )
    return summaries


class OpenAICurator:
    def __init__(
        self,
        config: LLMProviderConfig,
        run_context_json: str | None = None,
    ):
        api_key = os.environ.get(config.api_key_env)
        if not api_key:
            raise RuntimeError(f"Missing required environment variable: {config.api_key_env}")
        self.run_context_json = run_context_json
        self.llm = ChatOpenAI(
            base_url=config.base_url,
            api_key=api_key,
            model=config.model,
            max_tokens=config.max_output_tokens,
            reasoning_effort=config.reasoning_effort,
        )
        self.structured = self.llm.with_structured_output(CurationOutput)
        self.structured_batch = self.llm.with_structured_output(BatchCurationOutput)
        self.structured_rerank = self.llm.with_structured_output(BatchRerankOutput)
        self.model_id = config.model

    def evaluate_batch(self, candidates: list[CandidatePayload]) -> dict[int, CurationDecision]:
        if not candidates:
            return {}

        payloads = []
        for candidate in candidates:
            payloads.append(
                {
                    "candidate_id": candidate.candidate_id,
                    "artist": candidate.artist,
                    "title": candidate.title,
                    "scorecard": candidate.scorecard,
                }
            )

        messages = [("system", SYSTEM_PROMPT)]
        if self.run_context_json:
            messages.append(("system", f"Stable curation run context:\n{self.run_context_json}"))

        batch_json = json.dumps(payloads, sort_keys=True, separators=(",", ":"))
        messages.append(("human", f"Evaluate this batch of candidates:\n{batch_json}"))

        result = self.structured_batch.invoke(messages)
        output = BatchCurationOutput.model_validate(result) if isinstance(result, dict) else result

        expected_ids = {candidate.candidate_id for candidate in candidates}
        received_ids = [item.candidate_id for item in output.results]
        duplicate_ids = sorted(
            candidate_id
            for candidate_id in set(received_ids)
            if received_ids.count(candidate_id) > 1
        )
        unknown_ids = sorted(set(received_ids) - expected_ids)
        missing_ids = sorted(expected_ids - set(received_ids))
        errors = []
        if duplicate_ids:
            errors.append(f"duplicate candidate IDs: {duplicate_ids}")
        if unknown_ids:
            errors.append(f"unknown candidate IDs: {unknown_ids}")
        if missing_ids:
            errors.append(f"missing candidate IDs: {missing_ids}")
        if errors:
            raise ValueError("Invalid closed-cohort response: " + "; ".join(errors))

        ranked_items, ranks_repaired = normalise_batch_ranks(output.results)
        decisions = {}
        for rank, item in ranked_items:
            candidate = next(c for c in candidates if c.candidate_id == item.candidate_id)
            approved = item.approved or item.score >= 65
            material_deviations = list(item.material_deviations)
            if ranks_repaired:
                material_deviations.append(
                    "Provider ranks were duplicate or non-contiguous; order was normalized "
                    "by reported rank, score, and candidate ID."
                )
            decisions[item.candidate_id] = CurationDecision(
                approved=approved,
                score=item.score,
                reason=item.reason,
                tags=item.tags,
                risk_flags=item.risk_flags,
                scorecard=candidate.scorecard,
                prompt_version="2026-07-llm-final-v1",
                model_id=self.model_id,
                rank=rank,
                ordering_rationale=item.ordering_rationale,
                material_deviations=material_deviations,
                fallback=False,
            )
        return decisions

    def rerank_batch(
        self,
        candidates: list[CandidatePayload],
        decisions: dict[int, CurationDecision],
    ) -> tuple[dict[int, int], dict[int, str], bool]:
        """Globally compare already-evaluated chunks without repeating full evaluation."""
        summaries = build_rerank_summaries(candidates, decisions)
        messages = [
            (
                "system",
                "You are performing the final global ordering pass for tracks already evaluated "
                "in separate chunks. Return every supplied candidate_id exactly once with a unique "
                "contiguous rank from 1 to N. Do not change approval decisions or scores. Rank approved "
                "tracks first using the supplied scores, musical reasoning, selector trust states, "
                "explicit selector and producer preferences, circulation, exposure posture, and taste "
                "profile, then rejected tracks. Uncalibrated selectors are not trusted unless explicit "
                "manual preference is relevant; raw selector coverage is not selector quality. Return "
                "a concise ordering_rationale explaining each candidate's global position.",
            ),
            (
                "human",
                "Globally rank these evaluated candidates:\n"
                + json.dumps(summaries, sort_keys=True, separators=(",", ":")),
            ),
        ]
        result = self.structured_rerank.invoke(messages)
        output = BatchRerankOutput.model_validate(result) if isinstance(result, dict) else result

        expected_ids = {candidate.candidate_id for candidate in candidates}
        received_ids = [item.candidate_id for item in output.results]
        duplicate_ids = sorted(
            candidate_id
            for candidate_id in set(received_ids)
            if received_ids.count(candidate_id) > 1
        )
        unknown_ids = sorted(set(received_ids) - expected_ids)
        missing_ids = sorted(expected_ids - set(received_ids))
        errors = []
        if duplicate_ids:
            errors.append(f"duplicate candidate IDs: {duplicate_ids}")
        if unknown_ids:
            errors.append(f"unknown candidate IDs: {unknown_ids}")
        if missing_ids:
            errors.append(f"missing candidate IDs: {missing_ids}")
        if errors:
            raise ValueError("Invalid global rerank response: " + "; ".join(errors))

        ranks = sorted(item.rank for item in output.results)
        repaired = ranks != list(range(1, len(candidates) + 1))
        ordered = sorted(
            output.results,
            key=lambda item: (
                item.rank,
                -decisions[item.candidate_id].score,
                item.candidate_id,
            ),
        )
        return (
            {item.candidate_id: rank for rank, item in enumerate(ordered, start=1)},
            {item.candidate_id: item.ordering_rationale for item in output.results},
            repaired,
        )

    def evaluate(self, candidate: CandidatePayload) -> CurationDecision:
        payload: dict[str, Any] = {
            "artist": candidate.artist,
            "title": candidate.title,
            "scorecard": candidate.scorecard,
        }
        messages = [("system", SYSTEM_PROMPT)]
        if self.run_context_json:
            messages.append(("system", f"Stable curation run context:\n{self.run_context_json}"))
        candidate_json = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        messages.append(("human", f"Evaluate this candidate:\n{candidate_json}"))
        result = self.structured.invoke(messages)
        output = CurationOutput.model_validate(result) if isinstance(result, dict) else result
        approved = output.approved or output.score >= 65
        return CurationDecision(
            approved=approved,
            score=output.score,
            reason=output.reason,
            tags=output.tags,
            risk_flags=output.risk_flags,
            scorecard=candidate.scorecard,
            prompt_version="2026-07-llm-final-v1",
            model_id=self.model_id,
            rank=1,
            ordering_rationale="",
            material_deviations=[],
            fallback=False,
        )


def curation_error_decision(error: Exception) -> CurationDecision:
    error_name = error.__class__.__name__
    error_text = str(error)
    lower_name = error_name.lower()
    lower_text = error_text.lower()
    risk_flags = ["provider-error"]
    tags = ["curation-error"]
    if "contentfilter" in lower_name or "content filter" in lower_text:
        risk_flags.append("content-filter")
        reason = "Curation failed: provider content filter rejected the request."
    else:
        reason = f"Curation failed: {error_name}: {error_text}".strip()
    return CurationDecision(
        approved=False,
        score=0,
        reason=reason,
        tags=tags,
        risk_flags=risk_flags,
        fallback=True,
    )


class DryRunCurator:
    def evaluate_batch(self, candidates: list[CandidatePayload]) -> dict[int, CurationDecision]:
        decisions = {}
        for idx, c in enumerate(candidates, start=1):
            decision = self.evaluate(c)
            decision_dict = decision.model_dump()
            decision_dict["rank"] = idx
            decisions[c.candidate_id] = CurationDecision(**decision_dict)
        return decisions

    def evaluate(self, candidate: CandidatePayload) -> CurationDecision:
        approved = candidate.discovery_count > 1
        return CurationDecision(
            approved=approved,
            score=70 if approved else 20,
            reason="Dry run heuristic: repeated discoveries approved, single sightings rejected.",
            tags=["dry-run"],
            risk_flags=[] if approved else ["single-sighting"],
            fallback=False,
        )


class HeuristicCurator:
    def __init__(self, fallback_weights: dict[str, float], cause: str | None = None):
        self.weights = {
            "sets": 30.0,
            "selectors": 30.0,
            "affinity": 30.0,
            **fallback_weights,
        }
        self.cause = cause

    def _normalised_score(self, value: int | float, cap: int | float) -> float:
        if cap <= 0:
            return 0.0
        return min(float(value), float(cap)) / float(cap)

    def evaluate_batch(self, candidates: list[CandidatePayload]) -> dict[int, CurationDecision]:
        scored = [(candidate, self.evaluate(candidate)) for candidate in candidates]
        scored.sort(key=lambda item: (-item[1].score, item[0].candidate_id))
        return {
            candidate.candidate_id: decision.model_copy(update={"rank": rank})
            for rank, (candidate, decision) in enumerate(scored, start=1)
        }

    def evaluate(self, candidate: CandidatePayload) -> CurationDecision:
        set_cap = 10
        selector_cap = 5

        score = (
            self._normalised_score(candidate.set_count, set_cap) * self.weights.get("sets", 30.0)
            + self._normalised_score(len(candidate.selectors), selector_cap)
            * self.weights.get("selectors", 30.0)
            + self._normalised_score(candidate.artist_priority_score, 100.0)
            * self.weights.get("affinity", 30.0)
        )
        score = min(int(round(score)), 100)
        approved = score >= 50
        evidence_reason = (
            f"Evidence-only fallback score: {candidate.set_count} distinct set(s), "
            f"{len(candidate.selectors)} selector(s), and producer affinity "
            f"{candidate.artist_priority_score:.0f}/100."
        )
        reason = (
            f"LLM evaluation was unavailable ({self.cause}). {evidence_reason}"
            if self.cause
            else evidence_reason
        )
        return CurationDecision(
            approved=approved,
            score=score,
            reason=reason,
            tags=["deterministic-fallback", "closed-cohort"],
            risk_flags=["llm-fallback"] if self.cause else [],
            prompt_version="deterministic-fallback-v1",
            model_id="deterministic-fallback-v1",
            ordering_rationale="Ordered by deterministic evidence score, then candidate ID.",
            fallback=True,
        )
