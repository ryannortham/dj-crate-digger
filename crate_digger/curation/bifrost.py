from __future__ import annotations

import json
import os
from typing import Any

from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field

from crate_digger.config import LLMProviderConfig, RuleEngineConfig
from crate_digger.curation.prompts import SYSTEM_PROMPT
from crate_digger.curation.rules import RuleEngine
from crate_digger.models import CandidatePayload, CurationDecision


class CurationOutput(BaseModel):
    approved: bool
    score: int = Field(ge=0, le=100)
    reason: str
    tags: list[str] = Field(default_factory=list)
    risk_flags: list[str] = Field(default_factory=list)


class BatchCurationOutputItem(CurationOutput):
    candidate_id: int


class BatchCurationOutput(BaseModel):
    results: list[BatchCurationOutputItem]


class OpenAICurator:
    def __init__(
        self,
        config: LLMProviderConfig,
        rule_config: RuleEngineConfig,
        run_context_json: str | None = None,
    ):
        api_key = os.environ.get(config.api_key_env)
        if not api_key:
            raise RuntimeError(f"Missing required environment variable: {config.api_key_env}")
        self.run_context_json = run_context_json
        self.rule_engine = RuleEngine(rule_config)
        self.llm = ChatOpenAI(base_url=config.base_url, api_key=api_key, model=config.model)
        self.structured = self.llm.with_structured_output(CurationOutput)
        self.structured_batch = self.llm.with_structured_output(BatchCurationOutput)
        self.model_id = config.model

    def evaluate_batch(self, candidates: list[CandidatePayload]) -> dict[int, CurationDecision]:
        if not candidates:
            return {}

        payloads = []
        for candidate in candidates:
            math_score = self.rule_engine.calculate_score(
                candidate,
                candidate.producer_net_feedback,
                candidate.selector_net_feedback,
                candidate.track_net_feedback,
            )
            payloads.append(
                {
                    "candidate_id": candidate.candidate_id,
                    "artist": candidate.artist,
                    "title": candidate.title,
                    "set_count": candidate.set_count,
                    "selectors": candidate.selectors,
                    "tracklist_titles": candidate.tracklist_titles,
                    "matched_remixers": candidate.matched_remixers,
                    "artist_priority_score": candidate.artist_priority_score,
                    "baseline_math_score": math_score,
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

        decisions = {}
        for item in output.results:
            approved = item.approved or item.score >= 65
            decisions[item.candidate_id] = CurationDecision(
                approved=approved,
                score=item.score,
                reason=item.reason,
                tags=item.tags,
                risk_flags=item.risk_flags,
                scorecard=next(
                    candidate.scorecard for candidate in candidates if candidate.candidate_id == item.candidate_id
                ),
                prompt_version="2026-07-llm-final-v1",
                model_id=self.model_id,
            )
        return decisions

    def evaluate(self, candidate: CandidatePayload) -> CurationDecision:
        math_score = self.rule_engine.calculate_score(
            candidate,
            candidate.producer_net_feedback,
            candidate.selector_net_feedback,
            candidate.track_net_feedback,
        )
        payload: dict[str, Any] = {
            "artist": candidate.artist,
            "title": candidate.title,
            "discovery_count": candidate.discovery_count,
            "set_count": candidate.set_count,
            "selectors": candidate.selectors,
            "tracklist_titles": candidate.tracklist_titles,
            "genres": candidate.genres,
            "matched_remixers": candidate.matched_remixers,
            "recent_contexts": candidate.recent_contexts,
            "artist_priority_score": candidate.artist_priority_score,
            "baseline_math_score": math_score,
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
    )


class DryRunCurator:
    def evaluate_batch(self, candidates: list[CandidatePayload]) -> dict[int, CurationDecision]:
        return {c.candidate_id: self.evaluate(c) for c in candidates}

    def evaluate(self, candidate: CandidatePayload) -> CurationDecision:
        approved = candidate.discovery_count > 1
        return CurationDecision(
            approved=approved,
            score=70 if approved else 20,
            reason="Dry run heuristic: repeated discoveries approved, single sightings rejected.",
            tags=["dry-run"],
            risk_flags=[] if approved else ["single-sighting"],
        )


class HeuristicCurator:
    def __init__(self, fallback_weights: dict[str, float]):
        self.weights = fallback_weights

    def _normalised_score(self, value: int | float, cap: int | float) -> float:
        if cap <= 0:
            return 0.0
        return min(float(value), float(cap)) / float(cap)

    def evaluate_batch(self, candidates: list[CandidatePayload]) -> dict[int, CurationDecision]:
        return {c.candidate_id: self.evaluate(c) for c in candidates}

    def evaluate(self, candidate: CandidatePayload) -> CurationDecision:
        # Heuristic scoring formula:
        # Score = (Weight_Set * Sets) + (Weight_Selectors * Selectors)
        #       + (Weight_Discovery * log(DiscoveryCount))
        #       + (Weight_Affinity * PriorityScore)
        # Caps for normalization:
        set_cap = 10
        selector_cap = 5
        # Priority score is 0-100, so we normalize to 0-1.

        score = (
            self._normalised_score(candidate.set_count, set_cap) * self.weights.get("sets", 30.0)
            + self._normalised_score(len(candidate.selectors), selector_cap)
            * self.weights.get("selectors", 30.0)
            + self._normalised_score(candidate.artist_priority_score, 100.0)
            * self.weights.get("affinity", 30.0)
        )
        score = min(int(round(score)), 100)
        approved = score >= 50
        return CurationDecision(
            approved=approved,
            score=score,
            reason="",
            tags=["fallback-heuristic"],
            risk_flags=[],
        )
