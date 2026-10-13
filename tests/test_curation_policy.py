import pytest

from crate_digger.curation.policy import (
    RecommendationEvidence,
    validate_selector_only_concentration,
)


def test_selector_only_recommendations_cannot_blanket_approve_one_set() -> None:
    evidence = [
        RecommendationEvidence(
            candidate_id=candidate_id,
            source_sets=("set:trusted-selector",),
            selectors=("trusted selector",),
            has_independent_support=False,
        )
        for candidate_id in range(1, 5)
    ]

    with pytest.raises(ValueError, match="cannot blanket-approve a tracklist"):
        validate_selector_only_concentration(
            evidence,
            {1, 2, 3, 4},
            max_per_source_set=3,
            max_per_selector=4,
        )


def test_independently_supported_tracks_do_not_consume_selector_only_cap() -> None:
    evidence = [
        RecommendationEvidence(
            candidate_id=candidate_id,
            source_sets=("set:trusted-selector",),
            selectors=("trusted selector",),
            has_independent_support=candidate_id == 4,
        )
        for candidate_id in range(1, 5)
    ]

    validate_selector_only_concentration(
        evidence,
        {1, 2, 3, 4},
        max_per_source_set=3,
        max_per_selector=4,
    )
