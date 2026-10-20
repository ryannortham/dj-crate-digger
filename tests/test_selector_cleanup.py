"""Selector planning is local; removing its cache preserves song assessment and taste."""

import pytest
from conftest import own, track_id
from test_tracklists import OneSource

from crate_digger.app.config import AppConfig
from crate_digger.app.services import Services
from crate_digger.db import Database
from crate_digger.db.migrations import MIGRATIONS
from crate_digger.discovery.source import SearchResult


@pytest.mark.parametrize("mode", [{"dry_run": True}, {"prepare_only": True}, {}])
def test_fetch_never_constructs_a_judge(tmp_path, monkeypatch, mode):
    services = Services(AppConfig.model_validate({"database": {"path": tmp_path / "db"}}))
    own(services.db, "Collection Artist - Song")
    source = OneSource(SearchResult())
    monkeypatch.setattr(services, "tracklist_sources", lambda *args: [source])
    monkeypatch.setattr(services, "judge", lambda **kwargs: pytest.fail("Selector judge called"))

    result = services.tracklists_fetch(**mode)

    details = result["sources"][source.name]
    assert details["selection"] == {"method": "deterministic"}
    assert [row["name"] for row in details["plan"]] == ["Collection Artist"]
    assert not any("judgement" in row or "input_hash" in row for row in details["plan"])
    if mode:
        assert source.calls == []
    else:
        assert source.calls
    with services.db.read() as conn:
        assert conn.execute("SELECT COUNT(*) FROM judgements").fetchone()[0] == 0


def test_selector_migration_preserves_song_answers_reviews_preferences_and_history(tmp_path):
    db = Database(tmp_path / "old.db")
    with db.connect() as conn:
        for number, script in enumerate(MIGRATIONS[:19], 1):
            conn.executescript(f"{script}\nPRAGMA user_version = {number};")
    own(db, "Producer - Song")
    tid = track_id(db, "Producer - Song")
    with db.connect() as conn:
        for question in ["fit", f"fit_{tid}", "intent"]:
            db.judgements.put(
                conn,
                question,
                track_id=tid if question == "fit" else None,
                model="test",
                question=question,
                value=0.7,
            )
        for question in ["search_target_1", "search_target_value"]:
            db.judgements.put(
                conn,
                question,
                track_id=None,
                model="test",
                question=question,
                value=0.8,
            )
        db.settings.put(conn, "search_target_notes", "Retired guidance")
        db.settings.set_taste(conn, "notes", "Song taste")
        db.settings.put(conn, "model", {"weights": {"fit": 1}})
        db.people.set_pref(conn, "Producer", "dj", "favourite")
        db.reviews.set(conn, tid, "down")
        conn.execute(
            "INSERT INTO runs (id, kind, status, started_at) VALUES (1, 'sync', 'done', '2026-10-20')"
        )
        for sequence, event in enumerate(["search_targets_judging", "judging"], 1):
            conn.execute(
                "INSERT INTO run_events VALUES (1, ?, '2026-10-20', 0, ?, 'Progress', '{}')",
                (sequence, event),
            )
        retained = {
            table: [tuple(r) for r in conn.execute(f"SELECT * FROM {table}")]
            for table in ["tracks", "reviews", "review_history", "person_prefs", "runs"]
        }
        song_answers = [
            tuple(r)
            for r in conn.execute(
                "SELECT * FROM judgements WHERE question NOT GLOB 'search_target_*' ORDER BY input_hash"
            )
        ]

    assert db.migrate() == len(MIGRATIONS)
    assert db.migrate() == len(MIGRATIONS)
    with db.read() as conn:
        assert [
            tuple(r) for r in conn.execute("SELECT * FROM judgements ORDER BY input_hash")
        ] == song_answers
        assert db.settings.get(conn, "search_target_notes") is None
        assert db.settings.taste(conn).notes == "Song taste"
        assert db.settings.get(conn, "model") == {"weights": {"fit": 1}}
        assert [r["event"] for r in conn.execute("SELECT event FROM run_events")] == ["judging"]
        for table, rows in retained.items():
            assert [tuple(r) for r in conn.execute(f"SELECT * FROM {table}")] == rows
