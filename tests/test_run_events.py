from __future__ import annotations

import json
import threading
from concurrent.futures import ThreadPoolExecutor

from crate_digger.app.config import AppConfig
from crate_digger.app.redaction import Redactor
from crate_digger.app.runner import Runner
from crate_digger.app.services import Services
from crate_digger.db import runs
from crate_digger.db.migrations import MIGRATIONS
from crate_digger.plugins import SecretRef


def test_credential_redaction_is_idempotent_for_saved_and_reloaded_values():
    redactor = Redactor()
    value = {
        "client_secret": "private-client",
        "Set-Cookie": "private-cookie",
        "reason": 'Basic private-basic token="private-token" password=private-password',
        "pem": "-----BEGIN PRIVATE KEY-----private-pem-----END PRIVATE KEY-----",
    }
    clean = redactor.clean(value)
    assert redactor.clean(clean) == clean
    assert not any(
        word in json.dumps(clean)
        for word in (
            "private-client",
            "private-cookie",
            "private-basic",
            "private-token",
            "private-password",
            "private-pem",
        )
    )


def services(tmp_path):
    return Services(AppConfig.model_validate({"database": {"path": str(tmp_path / "db")}}))


def test_unreadable_secret_file_does_not_block_stored_data_diagnostics(tmp_path, monkeypatch):
    def unreadable(_):
        raise PermissionError("Unavailable credential file")

    monkeypatch.setattr(SecretRef, "read", unreadable)
    assert services(tmp_path).diagnostics_show()["status"] == "ok"


def test_events_and_failure_survive_a_new_service_and_runner(tmp_path, monkeypatch):
    app = services(tmp_path)

    def fetch(progress):
        progress("set_loading", {"url": "https://example.test/set", "raw_body": "not stored"})
        progress("set_loaded", {"tracks": 3, "title": "DJ @ Club"})
        raise RuntimeError("Source unavailable")

    monkeypatch.setattr(app, "tracklists_fetch", fetch)
    first = Runner(app).run("tracklists-fetch", {})
    restarted = services(tmp_path)
    restored = Runner(restarted).show(first["id"])
    assert restored == first
    assert restored["status"] == "failed" and "Source unavailable" in restored["error"]
    assert [e["event"] for e in restored["events"]] == [
        "run_started",
        "set_loading",
        "set_loaded",
        "run_failed",
    ]
    assert [e["sequence"] for e in restored["events"]] == [1, 2, 3, 4]
    assert all(e["recorded_at"] for e in restored["events"])
    assert "not stored" not in json.dumps(restored)


def test_interrupted_run_keeps_last_useful_progress(tmp_path):
    app = services(tmp_path)
    with app.db.connect() as conn:
        run_id = app.db.runs.start(conn, "sync", {})
        app.db.runs.record(
            conn, run_id, "set_loading", 12.5, "Loading one set", {"url": "https://example.test/1"}
        )
    recovered = Runner(services(tmp_path)).show(run_id)
    assert recovered["status"] == "failed" and recovered["error"] == "interrupted"
    assert [e["event"] for e in recovered["events"]] == ["set_loading", "run_interrupted"]
    assert recovered["events"][0]["url"] == "https://example.test/1"
    assert Runner(services(tmp_path)).show(run_id) == recovered


def test_idle_run_recovery_is_read_only(tmp_path):
    app = services(tmp_path)
    with app.db.read() as conn:
        app.db.runs.fail_interrupted(conn)


def test_redaction_covers_events_params_results_errors_and_legacy_reads(tmp_path, monkeypatch):
    monkeypatch.setenv("CRATE_DIGGER_TOKEN", "configured-secret-123")
    app = services(tmp_path)

    def fetch(progress):
        progress(
            "collection_failed",
            {
                "label": "Example",
                "error": "Bearer opaque-bearer token=query-secret https://user:p4ss@example.test/?api_key=url-secret configured-secret-123 explicit-secret",
            },
        )
        return {
            "headers": {"Authorization": "raw-header-secret"},
            "nested": {"refresh_token": "nested-secret"},
            "reason": "password='quoted secret'",
        }

    monkeypatch.setattr(app, "tracklists_fetch", fetch)
    result = Runner(app, secrets=("explicit-secret",)).run("tracklists-fetch", {})
    with app.db.connect() as conn:
        raw = json.dumps([tuple(r) for r in conn.execute("SELECT * FROM runs")]) + json.dumps(
            [tuple(r) for r in conn.execute("SELECT * FROM run_events")]
        )
    for secret in (
        "opaque-bearer",
        "query-secret",
        "p4ss",
        "url-secret",
        "configured-secret-123",
        "explicit-secret",
        "raw-header-secret",
        "nested-secret",
        "quoted secret",
    ):
        assert secret not in raw and secret not in json.dumps(result)
    assert "[redacted]" in raw
    # Old raw rows are also redacted on reads without rewriting the historical record.
    with app.db.connect() as conn:
        conn.execute("UPDATE runs SET error = 'Bearer old-bearer' WHERE id = ?", (result["id"],))
    assert "old-bearer" not in app.runs_show(result["id"])["error"]


def test_login_instructions_are_transient_and_not_saved_even_on_failure(tmp_path, monkeypatch):
    app = services(tmp_path)
    arrived, finish = threading.Event(), threading.Event()

    def login(name, progress):
        progress("login", {"message": "Open https://login.example.test/DEV-123 (code DEV-123)"})
        arrived.set()
        assert finish.wait(5)
        raise RuntimeError("Rejected DEV-123")

    monkeypatch.setattr(app, "integrations_login", login)
    runner = Runner(app)
    result = runner.submit("integrations-login", {"name": "test"})
    try:
        assert arrived.wait(5)
        assert "DEV-123" in json.dumps(runner.show(result["id"]))
        assert "DEV-123" not in json.dumps(app.runs_show(result["id"]))
        with app.db.connect() as conn:
            assert "DEV-123" not in json.dumps(
                [tuple(r) for r in conn.execute("SELECT * FROM run_events")]
            )
    finally:
        finish.set()
    # Join through this integration's lock; library work remains independent.
    with app.connection_lock("test"):
        final = runner.show(result["id"])
    assert final["status"] == "failed" and "DEV-123" not in json.dumps(final)


def test_event_retention_prunes_only_on_write_and_keeps_summaries(tmp_path, monkeypatch):
    monkeypatch.setattr(runs, "KEPT_EVENTS", 3)
    monkeypatch.setattr(runs, "KEPT_EVENT_RUNS", 2)
    app = services(tmp_path)
    ids = []
    with app.db.connect() as conn:
        for _ in range(3):
            run_id = app.db.runs.start(conn, "sync", {})
            ids.append(run_id)
            for event in range(5):
                app.db.runs.record(conn, run_id, "step", event, "Step", {"count": event})
            app.db.runs.finish(conn, run_id, "done")
        assert conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 3
        assert conn.execute("SELECT COUNT(*) FROM run_events").fetchone()[0] == 6
    assert app.runs_show(ids[0])["events"] == []
    assert app.runs_show(ids[0])["event_history"] == "expired"
    assert [e["sequence"] for e in app.runs_show(ids[-1])["events"]] == [3, 4, 5]
    assert app.runs_show(ids[-1])["events_truncated"]
    assert app.runs_show(ids[-1])["event_history"] == "partial"
    # Changing limits alone cannot make a read prune persisted data.
    monkeypatch.setattr(runs, "KEPT_EVENTS", 1)
    assert len(app.runs_show(ids[-1])["events"]) == 3


def test_event_history_distinguishes_available_and_unavailable_without_writing(tmp_path):
    app = services(tmp_path)
    with app.db.connect() as conn:
        run_id = app.db.runs.start(conn, "genres-recompute", {})
        app.db.runs.finish(conn, run_id, "done")
    assert app.runs_show(run_id)["event_history"] == "unavailable"
    with app.db.connect() as conn:
        app.db.runs.record(conn, run_id, "run_finished", 0, "Task finished", {})
    assert app.runs_show(run_id)["event_history"] == "complete"
    assert not app.runs_show(run_id)["events_truncated"]


def test_concurrent_progress_has_unique_ordered_sequences_and_bounded_payloads(
    tmp_path, monkeypatch
):
    app = services(tmp_path)

    def fetch(progress):
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(
                pool.map(
                    lambda i: progress("set_loaded", {"tracks": i, "title": "x" * 20000}), range(30)
                )
            )
        return {}

    monkeypatch.setattr(app, "tracklists_fetch", fetch)
    result = Runner(app).run("tracklists-fetch", {})
    assert result["status"] == "done"
    assert [e["sequence"] for e in result["events"]] == list(range(1, 33))
    assert [e["elapsed"] for e in result["events"]] == sorted(
        e["elapsed"] for e in result["events"]
    )
    with app.db.connect() as conn:
        assert (
            conn.execute(
                "SELECT MAX(length(payload)), MAX(length(line)) FROM run_events"
            ).fetchone()[0]
            <= 4096
        )


def test_migration_preserves_old_run_summaries_without_inventing_events(tmp_path):
    from crate_digger.db import Database

    db = Database(tmp_path / "old.db")
    with db.connect() as conn:
        for number, script in enumerate(MIGRATIONS[:13], start=1):
            conn.executescript(f"{script}\nPRAGMA user_version = {number};")
        conn.execute(
            "INSERT INTO runs (id,kind,status,params,result,error,started_at) VALUES (7,'sync','failed','{}','{}','reason','then')"
        )
        before = [tuple(r) for r in conn.execute("SELECT * FROM runs")]
    db.migrate()
    with db.connect() as conn:
        assert [tuple(r) for r in conn.execute("SELECT * FROM runs")] == before
        assert conn.execute("SELECT COUNT(*) FROM run_events").fetchone()[0] == 0
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    assert db.migrate() == len(MIGRATIONS)


def test_partial_result_keeps_redacted_failure_reason(tmp_path, monkeypatch):
    app = services(tmp_path)
    monkeypatch.setattr(
        app,
        "links_match",
        lambda progress: {
            "status": "partial",
            "outcomes": [{"error": "Lookup refused: Bearer private-credential"}],
        },
    )
    result = Runner(app).run("links-match", {})
    assert result["status"] == "failed"
    assert "Lookup refused" in result["error"]
    assert "private-credential" not in json.dumps(result)
    assert result["events"][-1]["event"] == "run_failed"


def test_run_errors_exclude_model_validation_and_successful_lookup_reasons(tmp_path, monkeypatch):
    app = services(tmp_path)
    monkeypatch.setattr(
        app,
        "sync",
        lambda progress: {
            "status": "failed",
            "model": {"status": "neutral", "validation": {"reason": "no_reliable_improvement"}},
            "enrichment": {"status": "done", "outcomes": [{"reason": "Already matched"}]},
            "error": "One assessment is incomplete",
            "source": {"status": "partial", "reason": "Source lookup incomplete"},
        },
    )
    result = Runner(app).run("sync", {})
    assert result["error"] == "One assessment is incomplete; Source lookup incomplete"
    assert result["result"]["model"]["validation"]["reason"] == "no_reliable_improvement"
    assert "no_reliable_improvement" not in result["events"][-1]["line"]
