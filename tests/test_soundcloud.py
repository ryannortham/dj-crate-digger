from datetime import UTC, datetime

from crate_digger.config import Tracklists1001Config
from crate_digger.db import Database
from crate_digger.loaders.soundcloud import SoundCloudResolver
from crate_digger.models import CurationDecision, Discovery


def _candidate(db: Database, media_ref: str = "941368") -> int:
    db.candidates.upsert_discovery(
        Discovery(
            artist="Artist",
            title="Track",
            source="1001tracklists",
            source_url="https://www.1001tracklists.com/tracklist/example.html",
            media_references={"soundcloud": media_ref},
        )
    )
    with db.connect() as conn:
        return int(conn.execute("SELECT id FROM candidate_tracks").fetchone()["id"])


def _payload(*results: dict[str, object]) -> dict[str, object]:
    return {"success": True, "data": list(results)}


def test_duplicate_discovery_updates_media_reference(tmp_path) -> None:
    db = Database(tmp_path / "test.db")
    db.init()
    candidate_id = _candidate(db, "111")

    inserted = db.candidates.upsert_discovery(
        Discovery(
            artist="Artist",
            title="Track",
            source="1001tracklists",
            source_url="https://www.1001tracklists.com/tracklist/example.html",
            media_references={"soundcloud": "222"},
        )
    )

    assert not inserted
    with db.connect() as conn:
        row = conn.execute(
            "SELECT source_item_id FROM candidate_media_references WHERE candidate_id = ?",
            (candidate_id,),
        ).fetchone()
    assert row["source_item_id"] == "222"


def test_preferred_result_skips_deleted_and_malformed_entries() -> None:
    result = SoundCloudResolver.preferred_result(
        _payload(
            {"source": "10", "playerId": "1", "isDeleted": True},
            {"source": "10", "playerId": "not-a-number", "isDeleted": False},
            {
                "source": "10",
                "playerId": "1720290579",
                "account": "expertsonly",
                "duration": "344",
                "isDeleted": False,
                "player": "<iframe>ignored</iframe>",
            },
            {"source": "10", "playerId": "999", "isDeleted": False},
        )
    )

    assert result == {
        "track_id": "1720290579",
        "account": "expertsonly",
        "duration_seconds": 344,
    }


def test_lookup_saves_match_and_structured_metadata(tmp_path) -> None:
    db = Database(tmp_path / "test.db")
    db.init()
    candidate_id = _candidate(db)
    resolver = SoundCloudResolver(
        Tracklists1001Config(),
        db,
        fetch_json=lambda _: _payload(
            {
                "source": "10",
                "playerId": "1720290579",
                "account": "expertsonly",
                "duration": "344",
                "isDeleted": False,
            }
        ),
    )

    summary = resolver.lookup_candidates([candidate_id])

    assert summary.matched == 1
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM soundcloud_matches").fetchone()
    assert row["soundcloud_track_id"] == "1720290579"
    assert row["soundcloud_account"] == "expertsonly"
    assert row["duration_seconds"] == 344
    assert row["source_url"].endswith("example.html")
    assert row["resolved_at"]
    assert row["last_attempted_at"]


def test_lookup_isolates_network_errors_and_continues(tmp_path) -> None:
    db = Database(tmp_path / "test.db")
    db.init()
    first = _candidate(db, "111")
    db.candidates.upsert_discovery(
        Discovery(
            artist="Other",
            title="Song",
            source="1001tracklists",
            source_url="https://www.1001tracklists.com/tracklist/other.html",
            media_references={"soundcloud": "222"},
        )
    )
    with db.connect() as conn:
        second = int(
            conn.execute("SELECT id FROM candidate_tracks WHERE artist = 'Other'").fetchone()["id"]
        )

    def fetch(item_id: str) -> dict[str, object]:
        if item_id == "111":
            raise OSError("network down")
        return _payload({"source": "10", "playerId": "22", "account": "ok", "isDeleted": False})

    summary = SoundCloudResolver(Tracklists1001Config(), db, fetch_json=fetch).lookup_candidates(
        [first, second]
    )

    assert (summary.matched, summary.failed) == (1, 1)


def test_lookup_respects_cooldown_and_force_retry(tmp_path) -> None:
    db = Database(tmp_path / "test.db")
    db.init()
    candidate_id = _candidate(db)
    db.soundcloud.save_attempt(candidate_id, datetime.now(UTC).isoformat())
    calls = 0

    def fetch(_: str) -> dict[str, object]:
        nonlocal calls
        calls += 1
        return _payload()

    resolver = SoundCloudResolver(Tracklists1001Config(), db, fetch_json=fetch)
    skipped = resolver.lookup_candidates([candidate_id])
    forced = resolver.lookup_candidates([candidate_id], force=True)

    assert skipped.skipped == 1
    assert forced.missed == 1
    assert calls == 1


def test_lookup_excludes_candidates_with_tidal_matches(tmp_path) -> None:
    db = Database(tmp_path / "test.db")
    db.init()
    candidate_id = _candidate(db)
    db.tidal.save_tidal_match(candidate_id, "99", "Artist", "Track", "https://tidal.test/99")

    summary = SoundCloudResolver(
        Tracklists1001Config(), db, fetch_json=lambda _: (_ for _ in ()).throw(AssertionError())
    ).lookup_candidates([candidate_id])

    assert summary.matched == summary.missed == summary.failed == 0


def test_backfill_scope_is_current_approved_unreviewed_queue(tmp_path) -> None:
    db = Database(tmp_path / "test.db")
    db.init()
    candidate_id = _candidate(db)
    db.candidates.save_evaluation(
        candidate_id,
        CurationDecision(
            approved=True,
            score=80,
            reason="fixture",
            tags=[],
            risk_flags=[],
        ),
    )

    rows = db.soundcloud.current_queue_candidates()

    assert [(row["id"], row["source_url"]) for row in rows] == [
        (candidate_id, "https://www.1001tracklists.com/tracklist/example.html")
    ]

    db.feedback.set_review(candidate_id, "positive")

    assert db.soundcloud.current_queue_candidates() == []
