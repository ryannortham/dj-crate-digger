from __future__ import annotations

import json
import os
from hashlib import sha256
from typing import Any

from langchain_openai import ChatOpenAI
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from crate_digger.config import (
    LLMProviderConfig,
    SelectorRecommendationPolicyConfig,
)
from crate_digger.curation.evidence import build_scorer_request
from crate_digger.curation.policy import (
    packet_recommendation_evidence,
    validate_selector_only_concentration,
)
from crate_digger.curation.prompts import (
    ALIGNMENT_MODIFIER_PROMPT,
    EVIDENCE_GROUNDED_SCORER_PROMPT,
    SYSTEM_PROMPT,
)
from crate_digger.models import (
    CandidatePayload,
    CurationDecision,
    LLMModifierOutput,
)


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


class BatchModifierOutput(BaseModel):
    results: list[LLMModifierOutput]


class EvidenceScoreOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    candidate_id: int = Field(strict=True)
    score: int = Field(ge=0, le=100, strict=True)
    evidence_ids: list[str] = Field(default_factory=list)
    reason: str = Field(min_length=1)
    musical_judgment: str = ""
    tags: list[str] = Field(default_factory=list)
    risk_flags: list[str] = Field(default_factory=list)


class BatchEvidenceScoreOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    results: list[EvidenceScoreOutput]


def validate_evidence_scores(
    output: BatchEvidenceScoreOutput,
    packets: list[dict[str, Any]],
    *,
    recommendation_score_cutoff: int | None = None,
    selector_policy: SelectorRecommendationPolicyConfig | None = None,
) -> dict[int, EvidenceScoreOutput]:
    expected_ids = {int(packet["candidate_id"]) for packet in packets}
    received_ids = [item.candidate_id for item in output.results]
    errors: list[str] = []
    if len(received_ids) != len(set(received_ids)):
        errors.append("duplicate candidate IDs")
    if set(received_ids) != expected_ids:
        errors.append(
            f"expected candidate IDs {sorted(expected_ids)}, received {sorted(set(received_ids))}"
        )
    packets_by_id = {int(packet["candidate_id"]): packet for packet in packets}
    for item in output.results:
        packet = packets_by_id.get(item.candidate_id)
        if packet is None:
            continue
        known_ids = set(packet.get("evidence_registry", {}))
        unknown = sorted(set(item.evidence_ids) - known_ids)
        if unknown:
            errors.append(f"candidate {item.candidate_id} cited unknown evidence IDs {unknown}")
        if item.reason.strip() and not item.evidence_ids:
            errors.append(
                f"candidate {item.candidate_id} supplied an evidence reason without evidence IDs"
            )
        lower_reason = item.reason.casefold()
        metadata = packet.get("metadata", {})
        unsupported_terms = {
            "bpm": (" bpm", "tempo is"),
            "key": (" in the key of ", "musical key is"),
            "release_date": ("released in", "release date is"),
            "genres": ("genre is", "genre:", " is house", " is techno"),
            "commercial_status": (
                "is commercial",
                "is underground",
                "mainstream track",
            ),
        }
        for field, terms in unsupported_terms.items():
            field_data = metadata.get(field, {})
            field_available = field_data.get("availability", {}).get("status") == "present"
            cited = f"metadata:{item.candidate_id}:{field}" in item.evidence_ids
            if not field_available and not cited and any(term in lower_reason for term in terms):
                errors.append(f"candidate {item.candidate_id} stated unavailable {field} as fact")
    if errors:
        raise ValueError("; ".join(errors))
    if recommendation_score_cutoff is not None and selector_policy is not None:
        validate_selector_only_concentration(
            (packet_recommendation_evidence(packet) for packet in packets),
            {
                item.candidate_id
                for item in output.results
                if item.score >= recommendation_score_cutoff
            },
            max_per_source_set=selector_policy.max_per_source_set,
            max_per_selector=selector_policy.max_per_selector,
        )
    return {item.candidate_id: item for item in output.results}


def build_modifier_request(
    candidates: list[dict[str, Any]],
    run_context: dict[str, Any] | None,
    *,
    validation_error: str | None = None,
) -> dict[str, Any]:
    """Serialize the exact provider request without constructing a provider client."""
    messages: list[list[str]] = [["system", ALIGNMENT_MODIFIER_PROMPT]]
    if run_context:
        messages.append(
            [
                "system",
                "Stable curation run context:\n"
                + json.dumps(run_context, sort_keys=True, separators=(",", ":")),
            ]
        )
    messages.append(
        [
            "human",
            "Review these already-selected candidates:\n"
            + json.dumps(candidates, sort_keys=True, separators=(",", ":")),
        ]
    )
    if validation_error:
        messages.append(
            [
                "human",
                "Repair the previous response. Keep the supplied candidates and evidence unchanged. "
                f"Validation errors: {validation_error}",
            ]
        )
    request = {
        "contract_version": "alignment-modifier-v1",
        "prompt_version": "2026-07-alignment-modifier-v1",
        "messages": messages,
    }
    request["request_hash"] = sha256(
        json.dumps(request, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    return request


def validate_modifier_output(
    output: BatchModifierOutput,
    candidates: list[dict[str, Any]],
) -> dict[int, LLMModifierOutput]:
    expected_ids = {int(candidate["candidate_id"]) for candidate in candidates}
    received_ids = [item.candidate_id for item in output.results]
    errors: list[str] = []
    if len(received_ids) != len(set(received_ids)):
        errors.append("duplicate candidate IDs")
    if set(received_ids) != expected_ids:
        errors.append(
            f"expected candidate IDs {sorted(expected_ids)}, received {sorted(set(received_ids))}"
        )
    evidence_by_candidate = {
        int(candidate["candidate_id"]): set(
            candidate.get("scorecard", {}).get("evidence_registry", {})
        )
        for candidate in candidates
    }
    for item in output.results:
        unknown = sorted(
            set(item.evidence_ids) - evidence_by_candidate.get(item.candidate_id, set())
        )
        if unknown:
            errors.append(f"candidate {item.candidate_id} cited unknown evidence IDs {unknown}")
        if item.modifier != 0 and not item.evidence_ids:
            errors.append(
                f"candidate {item.candidate_id} supplied a non-zero modifier without evidence"
            )
        if not item.reason.strip():
            errors.append(f"candidate {item.candidate_id} supplied an empty reason")
    if errors:
        raise ValueError("; ".join(errors))
    return {item.candidate_id: item for item in output.results}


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


class StructuredLLMCurator:
    def __init__(
        self,
        config: LLMProviderConfig,
        run_context_json: str | None = None,
        recommendation_score_cutoff: int = 65,
        selector_policy: SelectorRecommendationPolicyConfig | None = None,
    ):
        api_key = os.environ.get(config.api_key_env)
        if not api_key:
            raise RuntimeError(f"Missing required environment variable: {config.api_key_env}")
        self.run_context_json = run_context_json
        self.recommendation_score_cutoff = recommendation_score_cutoff
        self.selector_policy = selector_policy or SelectorRecommendationPolicyConfig()
        self.llm = ChatOpenAI(  # type: ignore[call-arg,arg-type]
            base_url=config.base_url,
            api_key=SecretStr(api_key),
            model=config.model,
            max_tokens=config.max_output_tokens,
            reasoning_effort=config.reasoning_effort,
        )
        self.structured = self.llm.with_structured_output(CurationOutput)
        self.structured_batch = self.llm.with_structured_output(BatchCurationOutput)
        self.structured_rerank = self.llm.with_structured_output(BatchRerankOutput)
        self.structured_modifier = self.llm.with_structured_output(BatchModifierOutput)
        self.structured_scorer = self.llm.with_structured_output(BatchEvidenceScoreOutput)
        self.model_id = config.model
        self.last_modifier_request: dict[str, Any] | None = None
        self.last_modifier_response: dict[str, Any] | None = None
        self.last_modifier_repaired = False
        self.last_scorer_requests: list[dict[str, Any]] = []
        self.last_scorer_responses: list[dict[str, Any]] = []
        self.last_scorer_repairs: list[bool] = []

    def evaluate_scores(
        self,
        packets: list[dict[str, Any]],
        *,
        calibration: bool = False,
    ) -> dict[int, EvidenceScoreOutput]:
        if not packets:
            return {}
        validation_error: str | None = None
        for attempt in range(2):
            request = build_scorer_request(
                packets,
                EVIDENCE_GROUNDED_SCORER_PROMPT,
                validation_error=validation_error,
                calibration=calibration,
            )
            self.last_scorer_requests.append(request)
            try:
                result = self.structured_scorer.invoke(request["messages"])
            except Exception as error:
                if _is_provider_invocation_failure(error):
                    raise RuntimeError(
                        "Evidence scorer provider invocation failed: "
                        f"{error.__class__.__name__}: {error}"
                    ) from error
                validation_error = f"{error.__class__.__name__}: {error}"[:1000]
                continue
            try:
                output = (
                    BatchEvidenceScoreOutput.model_validate(result)
                    if isinstance(result, dict)
                    else result
                )
                scores = validate_evidence_scores(
                    output,
                    packets,
                    recommendation_score_cutoff=getattr(self, "recommendation_score_cutoff", 65),
                    selector_policy=getattr(
                        self, "selector_policy", SelectorRecommendationPolicyConfig()
                    ),
                )
                self.last_scorer_responses.append(output.model_dump(mode="json"))
                self.last_scorer_repairs.append(attempt > 0)
                return scores
            except Exception as error:
                validation_error = f"{error.__class__.__name__}: {error}"[:1000]
        raise ValueError(
            "Invalid evidence-grounded scoring response after one repair attempt: "
            + str(validation_error)
        )

    def calibrate_scores(
        self,
        packets: list[dict[str, Any]],
        scores: dict[int, EvidenceScoreOutput],
    ) -> dict[int, EvidenceScoreOutput]:
        summaries = [
            {
                "candidate_id": packet["candidate_id"],
                "identity": packet["identity"],
                "score": scores[int(packet["candidate_id"])].score,
                "reason": scores[int(packet["candidate_id"])].reason,
                "musical_judgment": scores[int(packet["candidate_id"])].musical_judgment,
                "evidence_ids": scores[int(packet["candidate_id"])].evidence_ids,
                # The registry values remain available so the calibration pass cannot
                # introduce an evidence ID that did not belong to this candidate.
                "evidence_registry": packet["evidence_registry"],
                "metadata": packet["metadata"],
            }
            for packet in packets
        ]
        validation_error: str | None = None
        for attempt in range(2):
            request = build_scorer_request(
                summaries,
                EVIDENCE_GROUNDED_SCORER_PROMPT,
                validation_error=validation_error,
                calibration=True,
            )
            self.last_scorer_requests.append(request)
            try:
                result = self.structured_scorer.invoke(request["messages"])
            except Exception as error:
                if _is_provider_invocation_failure(error):
                    raise RuntimeError(
                        "Evidence calibration provider invocation failed: "
                        f"{error.__class__.__name__}: {error}"
                    ) from error
                validation_error = f"{error.__class__.__name__}: {error}"[:1000]
                continue
            try:
                output = (
                    BatchEvidenceScoreOutput.model_validate(result)
                    if isinstance(result, dict)
                    else result
                )
                calibrated = validate_evidence_scores(
                    output,
                    packets,
                    recommendation_score_cutoff=getattr(self, "recommendation_score_cutoff", 65),
                    selector_policy=getattr(
                        self, "selector_policy", SelectorRecommendationPolicyConfig()
                    ),
                )
                self.last_scorer_responses.append(output.model_dump(mode="json"))
                self.last_scorer_repairs.append(attempt > 0)
                return calibrated
            except Exception as error:
                validation_error = f"{error.__class__.__name__}: {error}"[:1000]
        raise ValueError(
            "Invalid evidence-grounded calibration response after one repair attempt: "
            + str(validation_error)
        )

    def evaluate_modifiers(
        self,
        candidates: list[dict[str, Any]],
        run_context: dict[str, Any] | None = None,
    ) -> dict[int, LLMModifierOutput]:
        if not candidates:
            return {}
        validation_error: str | None = None
        self.last_modifier_repaired = False
        for attempt in range(2):
            request = build_modifier_request(
                candidates,
                run_context,
                validation_error=validation_error,
            )
            self.last_modifier_request = request
            try:
                result = self.structured_modifier.invoke(request["messages"])
                output = (
                    BatchModifierOutput.model_validate(result)
                    if isinstance(result, dict)
                    else result
                )
                modifiers = validate_modifier_output(output, candidates)
                self.last_modifier_response = output.model_dump(mode="json")
                self.last_modifier_repaired = attempt > 0
                return modifiers
            except Exception as error:
                validation_error = f"{error.__class__.__name__}: {error}"[:1000]
        raise ValueError(
            "Invalid alignment modifier response after one repair attempt: " + str(validation_error)
        )

    def evaluate_batch(self, candidates: list[CandidatePayload]) -> dict[int, CurationDecision]:
        return self._evaluate_batch(candidates)

    def repair_batch(
        self,
        candidates: list[CandidatePayload],
        validation_error: Exception,
    ) -> dict[int, CurationDecision]:
        """Retry invalid structured output once with the validation failure attached."""
        return self._evaluate_batch(
            candidates,
            validation_error=(f"{validation_error.__class__.__name__}: {validation_error}")[:1000],
        )

    def _evaluate_batch(
        self,
        candidates: list[CandidatePayload],
        validation_error: str | None = None,
    ) -> dict[int, CurationDecision]:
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
        if validation_error:
            messages.append(
                (
                    "human",
                    "Your previous response was invalid. Return the same complete "
                    "candidate cohort with corrected structured output. Validation "
                    f"error: {validation_error}",
                )
            )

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


def _is_provider_invocation_failure(error: Exception) -> bool:
    """Return true for failures where replaying unchanged input is not a repair."""
    name = error.__class__.__name__.casefold()
    return any(
        marker in name
        for marker in (
            "ratelimit",
            "timeout",
            "connection",
            "authentication",
            "permission",
            "apierror",
        )
    )
