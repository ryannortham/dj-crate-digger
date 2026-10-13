from crate_digger.db import Database
from crate_digger.models import Discovery, RekordboxTrack


def test_entity_roles_and_preferences_are_independent(tmp_path) -> None:  # type: ignore[no-untyped-def]
    db = Database(tmp_path / "crate_digger.db")
    db.init()

    entity = db.entities.create("Dual Role Artist", ["producer", "selector"])
    entity_id = int(entity["id"])
    db.entities.set_preference(entity_id, "producer", "favorite")
    db.entities.set_preference(entity_id, "selector", "less")

    producers = db.entities.list("producer")
    selectors = db.entities.list("selector")

    assert producers[0]["preference"] == "favorite"
    assert selectors[0]["preference"] == "less"

    db.entities.clear_preference(entity_id, "producer")

    assert db.entities.list("producer")[0]["preference"] is None
    assert db.entities.list("selector")[0]["preference"] == "less"


def test_manual_entity_can_be_added_to_one_role(tmp_path) -> None:  # type: ignore[no-untyped-def]
    db = Database(tmp_path / "crate_digger.db")
    db.init()

    entity = db.entities.create("New Selector", ["selector"])

    assert [row["name"] for row in db.entities.list("selector")] == ["New Selector"]
    assert db.entities.list("producer") == []
    assert entity["roles"] == ["selector"]
    assert entity["role_lifecycle"][0]["lifecycle_status"] == "active"


def test_entity_role_lifecycle_is_visible_and_reactivates_on_observation(tmp_path) -> None:  # type: ignore[no-untyped-def]
    db = Database(tmp_path / "crate_digger.db")
    db.init()
    entity = db.entities.create("Lifecycle Selector", ["selector"])
    entity_id = int(entity["id"])

    db.entities.set_role_lifecycle(entity_id, "selector", "inactive")
    inactive = db.entities.get(entity_id)
    assert inactive is not None
    assert inactive["role_lifecycle"][0]["lifecycle_status"] == "inactive"
    assert inactive["role_lifecycle"][0]["deactivated_at"] is not None

    db.candidates.upsert_discovery(
        Discovery(
            artist="Lifecycle Producer",
            title="Lifecycle Track",
            source="test",
            source_url="https://example.test/lifecycle",
            context={"tracklist_title": "Lifecycle Selector @ Club"},
        )
    )
    active = db.entities.get(entity_id)
    assert active is not None
    assert active["role_lifecycle"][0]["lifecycle_status"] == "active"
    assert active["role_lifecycle"][0]["deactivated_at"] is None


def test_role_quality_uses_tracks_adopted_after_discovery(tmp_path) -> None:  # type: ignore[no-untyped-def]
    db = Database(tmp_path / "crate_digger.db")
    db.init()
    db.candidates.upsert_discovery(
        Discovery(
            artist="Collection Producer",
            title="Collection Track",
            source="test",
            source_url="https://example.test/set",
            context={"tracklist_title": "Collection Selector @ Club"},
            discovered_at="2026-01-01T00:00:00+00:00",
        )
    )

    db.library.upsert_rekordbox_tracks(
        [
            RekordboxTrack(
                artist="Collection Producer",
                title="Collection Track",
                canonical_artist="collection producer",
                canonical_title="collection track",
                canonical_key="collection producer:collection track",
                date_added="2025-12-01T00:00:00+00:00",
            )
        ]
    )
    assert db.entities.list("producer")[0]["quality"] == "Promising"
    assert db.entities.list("producer")[0]["adoption_count"] == 0

    db.library.upsert_rekordbox_tracks(
        [
            RekordboxTrack(
                artist="Collection Producer",
                title="Collection Track",
                canonical_artist="collection producer",
                canonical_title="collection track",
                canonical_key="collection producer:collection track",
                date_added="2026-02-01T00:00:00+00:00",
                play_count=3,
            )
        ]
    )

    producer = db.entities.list("producer")[0]
    selector = db.entities.list("selector")[0]
    assert producer["quality"] == "Promising"
    assert producer["adoption_count"] == 1
    assert selector["quality"] == "Promising"
    assert selector["adoption_count"] == 1


def test_selector_engagement_uses_only_adopted_discoveries(tmp_path) -> None:  # type: ignore[no-untyped-def]
    db = Database(tmp_path / "crate_digger.db")
    db.init()
    db.candidates.upsert_discovery(
        Discovery(
            artist="Outcome Producer",
            title="Outcome Track",
            source="test",
            source_url="https://example.test/outcome",
            context={"tracklist_title": "Outcome Selector @ Club"},
            discovered_at="2026-01-01T00:00:00+00:00",
        )
    )
    db.library.upsert_rekordbox_tracks(
        [
            RekordboxTrack(
                artist="Outcome Producer",
                title="Outcome Track",
                canonical_artist="outcome producer",
                canonical_title="outcome track",
                canonical_key="outcome producer:outcome track",
                date_added="2026-02-01T00:00:00+00:00",
                play_count=50,
                rating=2,
            )
        ]
    )

    selector = db.entities.list("selector")[0]

    # Plays are capped at 10 and ratings count separately at 5 points each.
    assert selector["engagement"] == 20
    assert selector["quality"] == "Promising"
    assert "attributable successful tracks" in str(selector["explanation"])


def test_still_learning_selectors_use_recent_observation_not_alphabetical_order(tmp_path) -> None:  # type: ignore[no-untyped-def]
    db = Database(tmp_path / "crate_digger.db")
    db.init()
    for selector, discovered_at in (
        ("Alpha Selector", "2026-01-01T00:00:00+00:00"),
        ("Zulu Selector", "2026-02-01T00:00:00+00:00"),
    ):
        db.candidates.upsert_discovery(
            Discovery(
                artist=f"{selector} Producer",
                title="Unknown Track",
                source="test",
                source_url=f"https://example.test/{selector}",
                context={"tracklist_title": f"{selector} @ Club"},
                discovered_at=discovered_at,
            )
        )

    selectors = db.entities.list("selector")

    assert [selector["name"] for selector in selectors] == ["Alpha Selector", "Zulu Selector"]
    assert all(selector["quality"] == "Uncalibrated" for selector in selectors)


def test_direct_producer_name_match_is_selector_diagnostic_only(tmp_path) -> None:  # type: ignore[no-untyped-def]
    db = Database(tmp_path / "crate_digger.db")
    db.init()
    db.library.upsert_rekordbox_tracks(
        [
            RekordboxTrack(
                artist="Played Selector",
                title="Played Track",
                canonical_artist="played selector",
                canonical_title="played track",
                canonical_key="played selector:played track",
                play_count=8,
            )
        ]
    )
    db.candidates.upsert_discovery(
        Discovery(
            artist="Other Producer",
            title="Other Track",
            source="test",
            source_url="https://example.test/played-selector",
            context={"tracklist_title": "Played Selector @ Club"},
        )
    )

    selector = db.entities.list("selector")[0]
    anchors = db.library.anchor_candidates()

    assert selector["quality"] == "Uncalibrated"
    diagnostic = selector["evidence"]["direct_collection_name_match"]
    assert diagnostic["tracks"] == 1
    assert diagnostic["diagnostic_only"] is True
    assert diagnostic["qualifies_trust"] is False
    selector_anchor = next(
        anchor
        for anchor in anchors
        if anchor.name == "Played Selector" and anchor.entity_type == "selector"
    )
    assert selector_anchor.evidence_state == "uncalibrated"
    assert selector_anchor.base_score == 0
