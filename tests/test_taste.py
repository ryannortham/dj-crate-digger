from crate_digger.config import AppConfig
from crate_digger.taste import (
    AnchorCandidate,
    apply_taste_profile,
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
        "min_anchor_priority": 18.0,
        "max_tracklist_age_days": 30,
        "exposure_posture": exposure_posture(100),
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
    assert [posture["posture_level"] for posture in postures] == list(range(5))
    assert [posture["saturation_penalty"] for posture in postures] == [0, 0.25, 0.5, 0.75, 1]
    assert [exploration_slots(10, value) for value in (0, 25, 50, 75, 100)] == [
        5,
        3,
        2,
        0,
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

    assert config.tracklists_1001.min_anchor_priority == 18.0
    assert config.tracklists_1001.max_tracklist_age_days == 30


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

    assert [anchor.candidate.canonical_name for anchor in plan] == [
        "a-newer",
        "z-newer",
    ]


def test_selector_plan_replaces_proven_slots_with_exploration_at_low_trust() -> None:
    candidates = [
        AnchorCandidate("Proven High", "proven-high", "selector", 80, True),
        AnchorCandidate("Proven Low", "proven-low", "selector", 40, True),
        AnchorCandidate("Unknown", "unknown", "selector", 0, True, "2026-07-10", True),
    ]

    plan = plan_anchors(candidates, familiarity=50, selector_trust=0, limit=2)

    assert [anchor.candidate.name for anchor in plan] == ["Proven High", "Unknown"]
    assert [anchor.kind for anchor in plan] == ["proven", "exploration"]
