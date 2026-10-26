from __future__ import annotations

import json

import anyio
from conftest import FakeApi, judge
from fastapi.testclient import TestClient

from crate_digger.app.config import AppConfig
from crate_digger.app.progress import stage
from crate_digger.app.runner import Runner
from crate_digger.app.services import Services
from crate_digger.db import runs
from crate_digger.interfaces.api.app import create_app
from crate_digger.interfaces.api.run_stream import events


def app_services(tmp_path):
    return Services(AppConfig.model_validate({"database": {"path": str(tmp_path / "db")}}))


def test_stage_summary_survives_pruning_and_restart(tmp_path, monkeypatch):
    services = app_services(tmp_path)
    monkeypatch.setattr(runs, "KEPT_EVENTS", 3)

    def dig(progress):
        with stage(progress, "collection", "Update your collection") as task:
            task.update(tracks=42)
        with stage(progress, "import", "Import selected sets") as task:
            task.update(sets=2, tracks=30)
        with stage(progress, "recommendations", "Update recommendations") as task:
            task(
                "judging",
                {"label": "Test", "done": 200, "total": 400, "requests": 1, "scope": "candidates"},
            )
            task.update(tracks=14, withheld=1)
        with stage(progress, "enrichment", "Find listening links and artwork") as task:
            task.update(warning="1 lookup failed; 2 deferred.")
        return {"status": "done"}

    monkeypatch.setattr(services, "sync", dig)
    result = Runner(services).run("sync", {})
    assert result["events_truncated"]
    stages = {s["id"]: s for s in result["progress"]["stages"]}
    assert stages["collection"]["tracks"] == 42
    assert stages["import"]["sets"] == 2
    assert stages["recommendations"]["done"] == 200
    assert stages["recommendations"]["total"] == 400
    assert stages["recommendations"]["withheld"] == 1
    assert stages["discovery"]["status"] == "skipped"
    assert stages["enrichment"]["warning"] == "1 lookup failed; 2 deferred."
    assert result["progress"]["sequence"] == result["events"][-1]["sequence"]
    assert Runner(Services(services.config)).show(result["id"]) == result


def test_failed_stage_keeps_finished_stages_and_skips_remaining_work(tmp_path, monkeypatch):
    services = app_services(tmp_path)

    def dig(progress):
        with stage(progress, "collection", "Update your collection"):
            pass
        with stage(progress, "import", "Import selected sets"):
            raise RuntimeError("Import failed: Bearer private-value")

    monkeypatch.setattr(services, "digs_start", dig)
    # Execute directly to isolate stage failure from draft reservation.
    runner = Runner(services)
    result = runner._execute("digs-start", dig, {}, None)
    assert [s["status"] for s in result["progress"]["stages"]] == [
        "done",
        "failed",
        "skipped",
        "skipped",
    ]
    assert "private-value" not in json.dumps(result)


def test_waiting_and_interrupted_stages_are_durable(tmp_path):
    services = app_services(tmp_path)
    with services.db.connect() as conn:
        queued = services.db.runs.start(conn, "digs-start", {})
    assert services.runs_show(queued)["progress"]["state"] == "queued"
    runner = Runner(services)
    recovered = runner.show(queued)
    assert recovered["status"] == "failed"
    assert all(s["status"] == "skipped" for s in recovered["progress"]["stages"])


def test_sequence_does_not_restart_when_an_entire_event_tail_expires(tmp_path, monkeypatch):
    services = app_services(tmp_path)
    monkeypatch.setattr(runs, "KEPT_EVENT_RUNS", 1)
    with services.db.connect() as conn:
        first = services.db.runs.start(conn, "sync", {})
        services.db.runs.record(conn, first, "run_started", 0, "Started", {})
        services.db.runs.start(conn, "sync", {})
        assert (
            conn.execute("SELECT COUNT(*) FROM run_events WHERE run_id=?", (first,)).fetchone()[0]
            == 0
        )
        saved = services.db.runs.record(conn, first, "step", 1, "Still running", {})
    assert saved["sequence"] == 2


def test_sse_authentication_replay_and_expired_cursor(tmp_path, monkeypatch):
    services = app_services(tmp_path)
    monkeypatch.setattr(runs, "KEPT_EVENTS", 3)
    monkeypatch.setattr(services, "tracklists_fetch", lambda progress: {})
    runner = Runner(services)
    run = runner.run("tracklists-fetch", {})
    with services.db.connect() as conn:
        for _ in range(5):
            services.db.runs.record(conn, run["id"], "step", 1, "Safe detail", {})
    with TestClient(create_app(services, token="secret")) as client:
        path = f"/api/runs/{run['id']}/events"
        assert client.get(path).status_code == 401
        headers = {"Authorization": "Bearer secret"}
        response = client.get(path + "?after=1", headers=headers)
        assert response.headers["content-type"].startswith("text/event-stream")
        assert response.headers["cache-control"] == "no-store"
        assert response.headers["x-accel-buffering"] == "no"
        assert "event: complete" in response.text
        data = json.loads(
            next(line[6:] for line in response.text.splitlines() if line.startswith("data: "))
        )
        assert data["reset"]
        assert len(data["run"]["events"]) == 3
        sequence = data["run"]["progress"]["sequence"]
        replay = client.get(path, headers=headers | {"Last-Event-ID": str(sequence - 1)})
        delta = json.loads(
            next(line[6:] for line in replay.text.splitlines() if line.startswith("data: "))
        )
        assert not delta["reset"]
        assert [e["sequence"] for e in delta["run"]["events"]] == [sequence]
        assert client.get(path + "?after=-1", headers=headers).status_code == 422
        assert client.get(path, headers=headers | {"Last-Event-ID": "invalid"}).status_code == 422
        assert client.get("/api/runs/99999/events", headers=headers).status_code == 404
        client.get("/")
        assert client.get(path, headers={"X-Crate-Digger-Web": "1"}).status_code == 200


def test_stream_delivers_committed_completion_even_without_a_new_sequence():
    initial = {
        "id": 1,
        "status": "running",
        "progress": {"sequence": 1},
        "events": [{"sequence": 1}],
    }
    terminal = initial | {"status": "done", "result": {"saved": True}}

    class Request:
        async def is_disconnected(self):
            return False

    class RunnerDouble:
        def show(self, run_id):
            return terminal

    async def collect():
        return [message async for message in events(RunnerDouble(), initial, 1, Request())]

    messages = anyio.run(collect)
    assert len(messages) == 2
    assert "event: snapshot" in messages[0]
    assert "event: complete" in messages[1]
    assert '"saved": true' in messages[1]


def test_progress_reports_completed_track_weights_instead_of_request_groups(tmp_path):
    # The real backend double exercises cache handling without any live API requests.
    from crate_digger.judging.questions import FIT

    services = app_services(tmp_path)
    reports = []
    assessment = judge(services.db, FakeApi(), progress=lambda e, p: reports.append((e, p)))
    assessment.ask_many([(None, "first", [FIT])], weights=[200], total=250)
    assessment.ask_many([(None, "second", [FIT])], weights=[50], offset=200, total=250)
    assert [(p["done"], p["total"]) for e, p in reports if e == "judging"] == [
        (0, 250),
        (200, 250),
        (200, 250),
        (250, 250),
    ]
