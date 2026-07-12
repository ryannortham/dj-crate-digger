import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType

import pytest
from fastapi.testclient import TestClient

from crate_digger import api
from crate_digger.config import AppConfig
from crate_digger.db import Database
from crate_digger.loaders.tidal import TidalLoader
from crate_digger.models import CandidatePayload, CurationDecision, Discovery
from crate_digger.pipeline import Pipeline
from crate_digger.reporting import investigation_rows


def _candidate(db: Database, artist: str, title: str, url: str, selector: str = "") -> int:
    context = {"tracklist_title": f"{selector} @ Club"} if selector else {}
    db.candidates.upsert_discovery(
        Discovery(artist=artist, title=title, source="test", source_url=url, context=context)
    )
    with db.connect() as conn:
        return int(
            conn.execute("SELECT id FROM candidate_tracks WHERE title = ?", (title,)).fetchone()[0]
        )


def _approve(db: Database, candidate_id: int, rank: int = 1, cohort_id: int | None = None) -> None:
    db.candidates.save_evaluation(
        candidate_id,
        CurationDecision(
            approved=True,
            score=90 - rank,
            rank=rank,
            reason="Phase 9 fixture",
            tags=[],
            risk_flags=[],
            ordering_rationale="Persisted fixture rank",
        ),
        cohort_id=cohort_id,
    )


def test_review_writes_replace_current_state_but_append_events(tmp_path: Path) -> None:
    db = Database(tmp_path / "reviews.sqlite")
    db.init()
    candidate_id = _candidate(db, "Artist", "Track", "https://example.test/review")

    db.feedback.set_review(candidate_id, "positive")
    db.feedback.set_review(candidate_id, "positive")
    db.feedback.set_review(candidate_id, "negative")

    with db.connect() as conn:
        current = conn.execute(
            "SELECT state FROM candidate_reviews WHERE candidate_id = ?", (candidate_id,)
        ).fetchone()
        events = conn.execute(
            "SELECT state FROM candidate_review_events WHERE candidate_id = ? ORDER BY id",
            (candidate_id,),
        ).fetchall()
    assert current["state"] == "negative"
    assert [row["state"] for row in events] == [
        "pending",
        "positive",
        "positive",
        "negative",
    ]
    assert db.feedback.get_candidate_feedback(candidate_id) == -1


def test_review_put_and_delete_api_project_current_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database_path = tmp_path / "review-api.sqlite"
    config_path = tmp_path / "config.yaml"
    config_path.write_text(f"database:\n  path: {database_path}\n", encoding="utf-8")
    monkeypatch.setenv("CRATE_DIGGER_CONFIG", str(config_path))
    db = Database(database_path)
    db.init()
    candidate_id = _candidate(db, "API Artist", "API Track", "https://example.test/api")

    with TestClient(api.app) as client:
        response = client.put(
            f"/api/v1/candidates/{candidate_id}/review", json={"state": "positive"}
        )
        cleared = client.delete(f"/api/v1/candidates/{candidate_id}/review")

    assert response.status_code == 200
    assert response.json()["state"] == "positive"
    assert cleared.status_code == 200
    assert cleared.json()["state"] == "pending"


def test_auto_expiry_is_lifecycle_only_and_neutral_for_trust(tmp_path: Path) -> None:
    db = Database(tmp_path / "expiry.sqlite")
    db.init()
    candidate_id = _candidate(
        db, "Expiry Producer", "Expiry Track", "https://example.test/expiry", "Expiry Selector"
    )
    _approve(db, candidate_id)
    old = (datetime.now(UTC) - timedelta(days=100)).isoformat()
    with db.connect() as conn:
        conn.execute(
            "UPDATE evaluations SET evaluated_at = ? WHERE candidate_id = ?", (old, candidate_id)
        )

    assert db.candidates.prune_stale_candidates(90) == 1
    with db.connect() as conn:
        review = conn.execute(
            "SELECT state, source FROM candidate_reviews WHERE candidate_id = ?", (candidate_id,)
        ).fetchone()
        selector = conn.execute(
            """
            SELECT re.evidence_json FROM entity_role_evidence re
            JOIN entities e ON e.id = re.entity_id
            WHERE e.name = 'Expiry Selector' AND re.role = 'selector'
            """
        ).fetchone()
    assert dict(review) == {"state": "auto_expired", "source": "auto"}
    assert '"positive_latest_reviews": 0' in selector["evidence_json"]
    assert '"negative_latest_reviews": 0' in selector["evidence_json"]


def test_role_specific_blocks_apply_immediately_to_queue_and_recuration(tmp_path: Path) -> None:
    db = Database(tmp_path / "blocks.sqlite")
    db.init()
    candidate_id = _candidate(db, "Dual Role", "Blocked Track", "https://example.test/block")
    _approve(db, candidate_id)
    entity = next(row for row in db.entities.list("producer") if row["name"] == "Dual Role")
    db.entities.create("Dual Role", ["selector"])

    db.entities.set_preference(int(entity["id"]), "selector", "block")
    assert [row["id"] for row in db.candidates.candidate_report_rows("approved", 10)] == [
        candidate_id
    ]

    db.entities.set_preference(int(entity["id"]), "producer", "block")
    assert db.candidates.candidate_report_rows("approved", 10) == []
    with db.connect() as conn:
        conn.execute("UPDATE evaluations SET approved = 0 WHERE candidate_id = ?", (candidate_id,))
    assert db.candidates.rejected_candidates(10) == []


def test_manual_blocked_selector_is_rejected(tmp_path: Path) -> None:
    cfg = AppConfig()
    cfg.database.path = tmp_path / "manual-block.sqlite"
    db = Database(cfg.database.path)
    db.init()
    entity = db.entities.create("Blocked Selector", ["selector"])
    db.entities.set_preference(int(entity["id"]), "selector", "block")

    with pytest.raises(ValueError, match="Blocked selector"):
        Pipeline(cfg).create_discovery_plan(selectors=["Blocked Selector"])


def test_queue_order_uses_persisted_cohort_rank(tmp_path: Path) -> None:
    db = Database(tmp_path / "order.sqlite")
    db.init()
    second = _candidate(db, "Artist B", "Second", "https://example.test/second")
    first = _candidate(db, "Artist A", "First", "https://example.test/first")
    _approve(db, second, rank=2)
    _approve(db, first, rank=1)

    rows = investigation_rows(db, AppConfig(), 10)
    assert [(row["title"], row["rank"]) for row in rows] == [("First", 1), ("Second", 2)]


def test_rediscovery_preserves_original_evaluation_chronology(tmp_path: Path) -> None:
    db = Database(tmp_path / "chronology.sqlite")
    db.init()
    candidate_id = _candidate(db, "Artist", "Chronology", "https://example.test/old")
    _approve(db, candidate_id)
    with db.connect() as conn:
        original = conn.execute(
            "SELECT evaluated_at FROM evaluations WHERE candidate_id = ?", (candidate_id,)
        ).fetchone()[0]

    db.candidates.upsert_discovery(
        Discovery(
            artist="Artist",
            title="Chronology",
            source="test",
            source_url="https://example.test/new",
        )
    )
    with db.connect() as conn:
        current = conn.execute(
            "SELECT evaluated_at FROM evaluations WHERE candidate_id = ?", (candidate_id,)
        ).fetchone()[0]
    assert current == original


def test_run_report_only_uses_the_runs_curation_cohort(tmp_path: Path) -> None:
    db = Database(tmp_path / "run-scope.sqlite")
    db.init()
    run_one = db.candidates.start_dig_run()
    candidate_id = _candidate(db, "Artist", "Scoped", "https://example.test/scoped")
    with db.connect() as conn:
        conn.execute("INSERT INTO run_candidates VALUES (?, ?)", (run_one, candidate_id))
    payload = CandidatePayload(candidate_id=candidate_id, artist="Artist", title="Scoped")
    cohort_one = db.candidates.create_curation_cohort(run_one, [payload], 1)
    _approve(db, candidate_id, cohort_id=cohort_one)

    run_two = db.candidates.start_dig_run()
    with db.connect() as conn:
        conn.execute("INSERT INTO run_candidates VALUES (?, ?)", (run_two, candidate_id))
    db.candidates.create_curation_cohort(run_two, [payload], 1)

    assert len(db.candidates.run_report_rows(run_one, 10)) == 1
    assert db.candidates.run_report_rows(run_two, 10) == []


def test_tidal_sync_is_idempotent_and_prunes_unsaved_tracks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = Database(tmp_path / "tidal.sqlite")
    db.init()
    candidate_id = _candidate(db, "Artist", "Saved", "https://example.test/saved")
    _approve(db, candidate_id)
    db.feedback.set_review(candidate_id, "positive")
    db.tidal.save_tidal_match(candidate_id, "tidal-1", "Artist", "Saved", "https://tidal/1", 99)

    class Playlist:
        id = "playlist-1"
        name = "Crate Digger Review"

        def __init__(self) -> None:
            self.tracks: list[str] = []

        def add(self, track_ids: list[str]) -> bool:
            self.tracks.extend(track_ids)
            return True

        def remove_by_id(self, track_id: str) -> bool:
            self.tracks.remove(track_id)
            return True

    playlist = Playlist()

    class User:
        def playlists(self) -> list[Playlist]:
            return [playlist]

    class Session:
        user = User()

        def load_session_file(self, path: str) -> bool:
            return True

    tidalapi = ModuleType("tidalapi")
    tidalapi.Session = Session  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "tidalapi", tidalapi)
    loader = TidalLoader(AppConfig().tidal, db)

    assert loader.sync() == 1
    assert loader.sync() == 0
    assert playlist.tracks == ["tidal-1"]
    db.feedback.set_review(candidate_id, "negative")
    assert loader.sync() == 0
    assert playlist.tracks == []
    with db.connect() as conn:
        entry = conn.execute("SELECT removed_at FROM playlist_entries").fetchone()
    assert entry["removed_at"] is not None
