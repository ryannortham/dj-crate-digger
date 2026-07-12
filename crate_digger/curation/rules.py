from crate_digger.config import RuleEngineConfig
from crate_digger.models import CandidatePayload


class RuleEngine:
    def __init__(self, config: RuleEngineConfig):
        self.config = config

    def calculate_score(
        self,
        candidate: CandidatePayload,
        producer_net_feedback: int = 0,
        selector_net_feedback: int = 0,
        track_net_feedback: int = 0,
    ) -> dict[str, float]:
        # 1. Producer Score (Additive)
        base_producer_score = min(max(candidate.artist_priority_score, 0.0), 100.0)
        producer_nudge = producer_net_feedback * self.config.nudge_step_points
        producer_score = min(max(base_producer_score + producer_nudge, 0.0), 100.0)

        # 2. Selector Score (Additive)
        base_selector_score = 50.0
        selector_nudge = selector_net_feedback * self.config.nudge_step_points
        selector_score = min(max(base_selector_score + selector_nudge, 0.0), 100.0)

        # 3. Baseline Confidence
        baseline = (producer_score * (self.config.producer_weight / 100.0)) + (
            selector_score * (self.config.selector_weight / 100.0)
        )

        # Track circulation is passed to the LLM as explicit evidence, not hidden score math.
        total = baseline + (track_net_feedback * 20.0)

        return {
            "total": min(max(total, 0.0), 100.0),
            "set_score": float(candidate.set_count),
            "producer_score": producer_score,
            "selector_score": selector_score,
            "producer_net_feedback": float(producer_net_feedback),
            "selector_net_feedback": float(selector_net_feedback),
            "track_net_feedback": float(track_net_feedback),
        }
