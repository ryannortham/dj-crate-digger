from crate_digger.config import RuleEngineConfig
from crate_digger.models import CandidatePayload


class RuleEngine:
    def __init__(self, config: RuleEngineConfig):
        self.config = config

    def calculate_nudge(self, net_feedback: int) -> float:
        nudge = net_feedback * self.config.nudge_step_percent
        return max(min(nudge, self.config.max_nudge_percent), -self.config.max_nudge_percent)

    def calculate_score(
        self,
        candidate: CandidatePayload,
        producer_net_feedback: int = 0,
        selector_net_feedback: int = 0,
        track_net_feedback: int = 0,
    ) -> dict[str, float]:
        # 1. Set Count Base Score
        sets = candidate.set_count
        if sets == 0:
            set_score = 0.0
        elif sets < self.config.sweet_spot_min_sets:
            set_score = 50.0  # 1 set is okay, but not the sweet spot
        elif sets <= self.config.sweet_spot_max_sets:
            set_score = 100.0  # Sweet spot
        elif sets >= self.config.overexposed_threshold:
            set_score = 10.0  # Overexposed penalty
        else:
            set_score = 70.0  # Between sweet spot and overexposed

        # 2. Producer Score
        # We normalize artist_priority_score (0-100)
        base_producer_score = min(max(candidate.artist_priority_score, 0.0), 100.0)
        producer_nudge = self.calculate_nudge(producer_net_feedback)
        producer_score = min(max(base_producer_score * (1.0 + producer_nudge), 0.0), 100.0)

        # 3. Selector Score
        # Let's say baseline selector score is 50.0. If you thumb-up their selections, it goes up.
        base_selector_score = 50.0
        selector_nudge = self.calculate_nudge(selector_net_feedback)
        selector_score = min(max(base_selector_score * (1.0 + selector_nudge), 0.0), 100.0)

        # Total Calculation
        total = (
            (set_score * (self.config.set_count_weight / 100.0))
            + (producer_score * (self.config.producer_weight / 100.0))
            + (selector_score * (self.config.selector_weight / 100.0))
        )

        # Apply direct track feedback
        if track_net_feedback > 0:
            total += 20.0
        elif track_net_feedback < 0:
            total -= 40.0

        return {
            "total": min(max(total, 0.0), 100.0),
            "set_score": set_score,
            "producer_score": producer_score,
            "selector_score": selector_score,
            "producer_net_feedback": producer_net_feedback,
            "selector_net_feedback": selector_net_feedback,
            "track_net_feedback": track_net_feedback,
        }
