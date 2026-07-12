import json
from pathlib import Path

from crate_digger.db import Database
from crate_digger.models import Discovery, RekordboxTrack


def _track(
    artist: str,
    title: str,
    *,
    date_added: str,
    play_count: int = 0,
    rating: int = 0,
) -> RekordboxTrack:
    canonical_artist = artist.lower()
    canonical_title = title.lower()
    return RekordboxTrack(
        artist=artist,
        title=title,
        canonical_artist=canonical_artist,
        canonical_title=canonical_title,
        canonical_key=f"{canonical_artist}:{canonical_title}",
        date_added=date_added,
        play_count=play_count,
        rating=rating,
    )


def _entity_evidence(db: Database, name: str, role: str) -> dict[str, object]:
    with db.connect() as conn:
        row = conn.execute(
            """
            SELECT re.state, re.score, re.in_recent_window, re.anchor_eligible,
                   re.projection_version, re.evidence_json
            FROM entity_role_evidence re
            JOIN entities e ON e.id = re.entity_id
            WHERE e.canonical_name = ? AND re.role = ?
            """,
            (name.lower(), role),
        ).fetchone()
    assert row is not None
    result = dict(row)
    result["evidence"] = json.loads(result.pop("evidence_json"))
    return result


def test_producer_affinity_caps_dimensions_and_keeps_old_producers_eligible(
    tmp_path: Path,
) -> None:
    db = Database(tmp_path / "bounded.sqlite")
    db.init()
    tracks = [
        _track(
            "Recent Producer",
            f"Recent {index}",
            date_added=f"2026-07-{20 - index:02d}",
            play_count=100,
            rating=5,
        )
        for index in range(12)
    ]
    tracks.append(
        _track(
            "Old Producer",
            "Old Track",
            date_added="2020-01-01",
            play_count=100,
            rating=5,
        )
    )

    db.library.upsert_rekordbox_tracks(tracks, recent_track_window=12)

    recent = _entity_evidence(db, "Recent Producer", "producer")
    old = _entity_evidence(db, "Old Producer", "producer")
    dimensions = recent["evidence"]["dimensions"]  # type: ignore[index]
    assert dimensions == {
        "adoption": 0.0,
        "capped_plays": 15.0,
        "lifetime_depth": 15.0,
        "ratings": 10.0,
        "recent_depth": 30.0,
        "review": 0.0,
    }
    assert old["in_recent_window"] == 0
    assert old["anchor_eligible"] == 1
    anchors = db.library.anchor_candidates()
    assert any(anchor.name == "Old Producer" and not anchor.in_recent_window for anchor in anchors)


def test_credit_roles_are_independent_and_incidental_unknown_never_anchor(tmp_path: Path) -> None:
    db = Database(tmp_path / "roles.sqlite")
    db.init()
    db.library.upsert_rekordbox_tracks(
        [
            _track(
                "Primary Producer & Collaborator",
                "Role Track (Remixer Remix)",
                date_added="2026-07-01",
                play_count=10,
                rating=5,
            )
        ]
    )
    with db.connect() as conn:
        for name, credit_type in (("Incidental Person", "incidental"), ("Mystery", "unknown")):
            entity_id = db.entities._get_or_create_entity(conn, name)
            db.entities._observe_role(conn, entity_id, "producer", "observed", "2026-07-01")
            conn.execute(
                """
                INSERT INTO collection_producer_credits (
                    collection_track_key, entity_id, credit_type, raw_name, parser_method,
                    parser_version, confidence, verification_status, in_recent_window,
                    first_seen_at, last_seen_at
                ) VALUES ('synthetic:track', ?, ?, ?, 'test', '1', 1, 'parsed', 1,
                          '2026-07-01', '2026-07-01')
                """,
                (entity_id, credit_type, name),
            )
        db.evidence.rebuild_projections(conn)

    primary = _entity_evidence(db, "Primary Producer", "producer")
    collaborator = _entity_evidence(db, "Collaborator", "producer")
    remixer = _entity_evidence(db, "Remixer", "producer")
    assert primary["score"] > remixer["score"] > collaborator["score"]
    assert _entity_evidence(db, "Incidental Person", "producer")["anchor_eligible"] == 0
    assert _entity_evidence(db, "Mystery", "producer")["anchor_eligible"] == 0


def test_selector_trust_uses_normalized_attribution_latest_review_and_not_volume(
    tmp_path: Path,
) -> None:
    db = Database(tmp_path / "selector.sqlite")
    db.init()
    for index in range(5):
        db.candidates.upsert_discovery(
            Discovery(
                artist=f"Producer {index}",
                title=f"Track {index}",
                source="1001Tracklists",
                source_url=f"HTTPS://Example.test/set-{index}/?tracking=x#cue",
                context={"tracklist_title": "Evidence Selector @ Club"},
                discovered_at=f"2026-0{index + 1}-01T00:00:00+00:00",
            )
        )
    selector = db.entities.list("selector")[0]
    assert selector["state"] == "uncalibrated"
    assert selector["score"] == 0

    with db.connect() as conn:
        candidate_ids = [
            row["id"] for row in conn.execute("SELECT id FROM candidate_tracks ORDER BY id LIMIT 3")
        ]
        for index, candidate_id in enumerate(candidate_ids):
            conn.execute(
                "INSERT INTO feedback_events (candidate_id, direction, source, created_at) "
                "VALUES (?, 1, 'user', ?)",
                (candidate_id, f"2026-0{index + 1}-02T00:00:00+00:00"),
            )
        conn.execute(
            "INSERT INTO feedback_events (candidate_id, direction, source, created_at) "
            "VALUES (?, -1, 'user', '2026-04-01T00:00:00+00:00')",
            (candidate_ids[0],),
        )
        db.evidence.rebuild_projections(conn, projected_at="2026-07-01T00:00:00+00:00")

    evidence = _entity_evidence(db, "Evidence Selector", "selector")
    details = evidence["evidence"]
    assert evidence["state"] == "proven"
    assert details["positive_latest_reviews"] == 2  # type: ignore[index]
    assert details["negative_latest_reviews"] == 1  # type: ignore[index]
    assert details["distinct_successful_tracks"] == 2  # type: ignore[index]
    assert details["distinct_success_dates"] == 2  # type: ignore[index]
    assert details["attributable_outcomes"] == 5  # type: ignore[index]


def test_scorecard_aggregates_producers_deterministically_without_collaboration_inflation(
    tmp_path: Path,
) -> None:
    db = Database(tmp_path / "scorecard.sqlite")
    db.init()
    db.library.upsert_rekordbox_tracks(
        [
            _track("Anchor", "Owned", date_added="2026-07-01", play_count=10, rating=5),
            _track("Second", "Owned", date_added="2026-07-02", play_count=1),
        ]
    )
    db.candidates.upsert_discovery(
        Discovery(
            artist="Anchor & Second & Unknown Collaborator",
            title="Candidate",
            source="test",
            source_url="https://example.test/candidate",
        )
    )
    candidate = db.candidates.unevaluated_candidates(1)[0]
    signal = db.candidates.candidate_signal(candidate["id"], candidate["title"])
    scorecard = db.candidates.candidate_scorecard(
        candidate["id"], signal, 0, {"track": 0, "producer": 0, "selector": 0}
    )

    producer_scores = [
        producer["score"] for producer in scorecard["producers"] if producer["score"] is not None
    ]
    assert scorecard["producer_affinity"]["score"] == max(producer_scores)
    assert [producer["name"] for producer in scorecard["producers"]] == [
        "Anchor",
        "Second",
        "Unknown Collaborator",
    ]
    assert "cannot increase" in scorecard["producer_affinity"]["aggregation"]


def test_role_preferences_apply_independently_to_projection_and_plan(tmp_path: Path) -> None:
    db = Database(tmp_path / "preferences.sqlite")
    db.init()
    db.library.upsert_rekordbox_tracks(
        [_track("Dual Role", "Owned", date_added="2026-01-01", play_count=1)]
    )
    db.candidates.upsert_discovery(
        Discovery(
            artist="Other",
            title="Candidate",
            source="test",
            source_url="https://example.test/dual",
            context={"tracklist_title": "Dual Role @ Club"},
        )
    )
    with db.connect() as conn:
        entity_id = conn.execute(
            "SELECT id FROM entities WHERE canonical_name = 'dual role'"
        ).fetchone()["id"]
    db.entities.set_preference(entity_id, "producer", "less")
    db.entities.set_preference(entity_id, "selector", "favorite")

    producer = _entity_evidence(db, "Dual Role", "producer")
    selector = _entity_evidence(db, "Dual Role", "selector")
    assert producer["evidence"]["preference_points"] == -15.0  # type: ignore[index]
    assert selector["evidence"]["preference_points"] == 30.0  # type: ignore[index]
    assert selector["state"] == "uncalibrated"
    assert selector["anchor_eligible"] == 1
    anchor = next(anchor for anchor in db.library.anchor_candidates() if anchor.name == "Dual Role")
    assert anchor.entity_type == "selector"
    assert anchor.preference == "favorite"
