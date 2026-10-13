from crate_digger.config import AppConfig
from crate_digger.taste import (
    AnchorCandidate,
    apply_taste_profile,
    build_taste_intent,
    exploration_slots,
    exposure_posture,
    nearest_taste_stop,
    plan_anchors,
    profile_effects,
    rank_entries,
)


def test_taste_profile_effects_are_bounded() -> None:
    effects = profile_effects(
        {"familiarity": 100, "selector_trust": 0, "exposure": 100, "freshness": 0}
    )

    assert effects == {
        "max_tracklist_age_days": 30,
        "exposure_preference": exposure_posture(100),
        "source_allocation": {
            "unfamiliar_producer_share": 0.0,
            "exploratory_selector_share": 0.4,
        },
    }


def test_taste_profile_uses_five_explicit_stops() -> None:
    assert [nearest_taste_stop(value) for value in (0, 25, 50, 75, 100)] == [
        0,
        25,
        50,
        75,
        100,
    ]


def test_exposure_postures_are_five_monotonic_levels() -> None:
    postures = [exposure_posture(value) for value in (0, 25, 50, 75, 100)]

    assert [posture["posture"] for posture in postures] == [
        "permissive",
        "open",
        "balanced",
        "selective",
        "strict",
    ]
    assert all("instruction" in posture for posture in postures)
    assert all("saturation_penalty" not in posture for posture in postures)
    assert [exploration_slots(10, value) for value in (0, 25, 50, 75, 100)] == [
        4,
        3,
        2,
        1,
        0,
    ]


def test_rank_entries_preserves_producer_evidence_order() -> None:
    ranked = rank_entries(
        [
            {"canonical_name": "known", "base_score": 80.0},
            {"canonical_name": "new", "base_score": 20.0},
        ],
        preference=0,
    )

    assert [entry["canonical_name"] for entry in ranked] == ["known", "new"]
    assert [entry["rank_change"] for entry in ranked] == [0, 0]


def test_neutral_familiarity_preserves_existing_ranking() -> None:
    ranked = rank_entries(
        [
            {"canonical_name": "known", "base_score": 80.0},
            {"canonical_name": "new", "base_score": 20.0},
        ],
        preference=50,
    )

    assert [entry["canonical_name"] for entry in ranked] == ["known", "new"]
    assert [entry["rank_change"] for entry in ranked] == [0, 0]


def test_apply_taste_profile_changes_next_dig_configuration() -> None:
    config = AppConfig()
    config.taste_profile.familiarity = 100
    config.taste_profile.exposure = 100
    config.taste_profile.freshness = 0

    apply_taste_profile(config)

    assert config.tracklists_1001.min_anchor_priority == 8.5
    assert config.tracklists_1001.max_tracklist_age_days == 30


def test_taste_intent_is_canonical_and_versioned() -> None:
    profile = {"familiarity": 75, "selector_trust": 25, "exposure": 75, "freshness": 0}

    first = build_taste_intent(profile, policy_version="cohort_ranker_v1")
    second = build_taste_intent(
        dict(reversed(list(profile.items()))), policy_version="cohort_ranker_v1"
    )

    assert first.schema_version == "taste-intent-v2"
    assert first.canonical_json() == second.canonical_json()
    assert first.canonical_hash == second.canonical_hash
    assert first.freshness["max_tracklist_age_days"] == 30
    assert "saturation_penalty" not in first.exposure_preference


def test_selector_trust_reserves_exploration_without_reversing_proven_order() -> None:
    candidates = [
        AnchorCandidate("Proven High", "proven-high", "selector", 80, True),
        AnchorCandidate("Proven Low", "proven-low", "selector", 40, True),
        AnchorCandidate(
            "Unknown Recent", "unknown-recent", "selector", 0, True, "2026-07-10", True
        ),
    ]

    low_trust = plan_anchors(candidates, familiarity=50, selector_trust=0, limit=4)
    high_trust = plan_anchors(candidates, familiarity=50, selector_trust=100, limit=4)

    assert [anchor.candidate.name for anchor in low_trust] == [
        "Proven High",
        "Proven Low",
        "Unknown Recent",
    ]
    assert low_trust[-1].kind == "exploration"
    assert [anchor.candidate.name for anchor in high_trust] == ["Proven High", "Proven Low"]


def test_exploration_candidates_use_recent_discovery_then_canonical_name() -> None:
    candidates = [
        AnchorCandidate("Older", "z-older", "selector", 0, True, "2026-07-01", True),
        AnchorCandidate("Newer B", "z-newer", "selector", 0, True, "2026-07-10", True),
        AnchorCandidate("Newer A", "a-newer", "selector", 0, True, "2026-07-10", True),
    ]

    plan = plan_anchors(candidates, familiarity=50, selector_trust=0, limit=4)

    assert [anchor.candidate.canonical_name for anchor in plan] == ["a-newer", "z-newer"]


def test_selector_plan_replaces_proven_slots_with_exploration_at_low_trust() -> None:
    candidates = [
        AnchorCandidate("Proven High", "proven-high", "selector", 80, True),
        AnchorCandidate("Proven Low", "proven-low", "selector", 40, True),
        AnchorCandidate("Unknown", "unknown", "selector", 0, True, "2026-07-10", True),
    ]

    plan = plan_anchors(candidates, familiarity=50, selector_trust=0, limit=2)

    assert [anchor.candidate.name for anchor in plan] == ["Proven High", "Unknown"]
    assert [anchor.kind for anchor in plan] == ["proven", "exploration"]


def test_less_is_never_selected_automatically() -> None:
    plan = plan_anchors(
        [
            AnchorCandidate(
                "Less Producer",
                "less-producer",
                "producer",
                100,
                True,
                preference="less",
            ),
            AnchorCandidate("Default Producer", "default-producer", "producer", 50, True),
        ],
        familiarity=100,
        selector_trust=100,
        limit=2,
    )

    assert [anchor.candidate.name for anchor in plan] == ["Default Producer"]


def test_familiarity_and_selector_trust_change_source_mix() -> None:
    candidates = (
        [
            AnchorCandidate(
                f"Collection {index}",
                f"collection-{index}",
                "producer",
                80 - index,
                True,
                collection_backed=True,
            )
            for index in range(5)
        ]
        + [
            AnchorCandidate(
                f"Unfamiliar {index}",
                f"unfamiliar-{index}",
                "producer",
                30 - index,
                True,
                collection_backed=False,
                unfamiliar_eligible=True,
            )
            for index in range(5)
        ]
        + [
            AnchorCandidate(
                f"Selector {index}",
                f"selector-{index}",
                "selector",
                10 - index,
                True,
                is_uncalibrated=True,
                collection_backed=False,
            )
            for index in range(5)
        ]
    )

    exploratory = plan_anchors(candidates, familiarity=0, selector_trust=0, limit=10)
    conservative = plan_anchors(candidates, familiarity=100, selector_trust=100, limit=10)

    assert sum(anchor.candidate.unfamiliar_eligible for anchor in exploratory) == 4
    assert sum(anchor.candidate.entity_type == "selector" for anchor in exploratory) == 4
    assert all(anchor.kind == "proven" for anchor in conservative)
