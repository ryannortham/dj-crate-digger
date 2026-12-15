from __future__ import annotations

import json

import anyio
from auth_helpers import create_owner_app as create_app
from conftest import FakeApi, judge
from fastapi.testclient import TestClient

from crate_digger.app.config import AppConfig
from crate_digger.app.progress import stage
from crate_digger.app.runner import Runner
from crate_digger.app.services import Services
from crate_digger.db import runs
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
        with stage(progress, "genres", "Categorise track genres") as task:
            task.update(
                assigned=24,
                withheld=1,
                pending=0,
                resolved_locally=18,
                model_cached=4,
                model_fresh=3,
                model_failed=0,
            )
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
    assert stages["genres"]["status"] == "done"
    for field, expected in dict(
        assigned=24,
        withheld=1,
        pending=0,
        resolved_locally=18,
        model_cached=4,
        model_fresh=3,
        model_failed=0,
    ).items():
        assert stages["genres"][field] == expected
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


def test_refresh_counts_survive_runner_redaction_and_sse(tmp_path, monkeypatch):
    services = app_services(tmp_path)

    def dig(progress):
        with stage(progress, "recommendations", "Update recommendations") as task:
            task.update(
                retained=1370,
                deferred=0,
                refresh={
                    "new": 1331,
                    "existing": 500,
                    "limit": 500,
                    "refreshed": 1829,
                    "failed": 2,
                    "private": "Bearer private-value",
                    "requested": "Bearer private-value",
                },
            )
        return {}

    monkeypatch.setattr(services, "sync", dig)
    run = Runner(services).run("sync", {})
    expected = {"new": 1331, "existing": 500, "limit": 500, "refreshed": 1829, "failed": 2}
    summary = next(s for s in run["progress"]["stages"] if s["id"] == "recommendations")
    assert summary["refresh"] == expected
    assert summary["retained"] == 1370 and summary["deferred"] == 0
    with TestClient(create_app(services, token="secret")) as client:
        response = client.get(
            f"/api/runs/{run['id']}/events", headers={"Authorization": "Bearer secret"}
        )
        message = json.loads(
            next(line[6:] for line in response.text.splitlines() if line.startswith("data: "))
        )
    stage_data = next(
        s for s in message["run"]["progress"]["stages"] if s["id"] == "recommendations"
    )
    assert stage_data["refresh"] == expected
    assert "private-value" not in response.text


def test_stage_activity_keeps_processed_items_counters_and_redaction_after_pruning(
    tmp_path, monkeypatch
):
    from crate_digger.app.run_progress import KEPT_ACTIVITY

    services = app_services(tmp_path)
    monkeypatch.setattr(runs, "KEPT_EVENTS", 3)

    def dig(progress):
        with stage(progress, "collection", "Update your collection") as task:
            task("collection_reading", {"label": "Library"})
            task("collection_read", {"label": "Library", "tracks": 42, "source": "/private/db"})
        with stage(progress, "recommendations", "Update recommendations") as task:
            for done in (0, 100, 200):
                task(
                    "judging",
                    {
                        "label": "Judge",
                        "done": done,
                        "total": 200,
                        "requests": 1,
                        "scope": "reviews",
                    },
                )
            task(
                "judging",
                {"label": "Judge", "done": 50, "total": 50, "requests": 2, "scope": "candidates"},
            )
            task.update(detail="Recommendations updated", tracks=40)
        with stage(progress, "enrichment", "Find listening links and artwork") as task:
            for index in range(KEPT_ACTIVITY + 5):
                task(
                    "link_matched",
                    {
                        "label": "Catalogue",
                        "track": f"Artist - Track {index} Bearer private-value",
                        "outcome": "matched",
                        "done": index + 1,
                        "total": KEPT_ACTIVITY + 5,
                        "error": "",
                    },
                )
        return {}

    monkeypatch.setattr(services, "sync", dig)
    result = Runner(services).run("sync", {})
    assert result["status"] == "done"
    stages = {s["id"]: s for s in result["progress"]["stages"]}
    collection = stages["collection"]["activity"]
    assert [a["detail"] for a in collection] == [
        "Reading your Library collection",
        "Library: 42 tracks read",
    ]
    assert "/private/db" not in json.dumps(collection)
    assessment = stages["recommendations"]["activity"]
    assert len(assessment) == 3
    assert "200 of 200 reviewed tracks" in assessment[0]["detail"]
    assert "50 of 50 candidate tracks" in assessment[1]["detail"]
    enrichment = stages["enrichment"]
    assert len(enrichment["activity"]) == KEPT_ACTIVITY
    assert enrichment["activity_count"] == KEPT_ACTIVITY + 5
    assert "Track 5" in enrichment["activity"][0]["detail"]
    assert "private-value" not in json.dumps(enrichment)
    assert result["events_truncated"]
    assert Runner(Services(services.config)).show(result["id"])["progress"] == result["progress"]


def test_waiting_and_interrupted_stages_are_durable(tmp_path):
    services = app_services(tmp_path)
    with services.db.connect() as conn:
        queued = services.db.runs.start(conn, "digs-start", {})
    assert services.runs_show(queued)["progress"]["state"] == "queued"
    runner = Runner(services)
    recovered = runner.show(queued)
    assert recovered["status"] == "failed"
    assert all(s["status"] == "skipped" for s in recovered["progress"]["stages"])


def test_older_stage_snapshots_recover_activity_from_retained_events_without_writing(tmp_path):
    services = app_services(tmp_path)
    with services.db.connect() as conn:
        run_id = services.db.runs.start(conn, "sync", {})
        services.db.runs.record(
            conn,
            run_id,
            "collection_read",
            2,
            "Library read",
            {"stage_id": "collection", "label": "Library", "tracks": 42},
        )
        snapshot = services.db.runs.progress(conn, run_id)
        snapshot["stages"][0].pop("activity")
        snapshot["stages"][0].pop("activity_count")
        original = json.dumps(snapshot)
        conn.execute("UPDATE run_progress SET snapshot=? WHERE run_id=?", (original, run_id))
    restored = services.runs_show(run_id)
    assert restored["progress"]["stages"][0]["activity"][0]["detail"] == "Library: 42 tracks read"
    with services.db.read() as conn:
        assert (
            conn.execute("SELECT snapshot FROM run_progress WHERE run_id=?", (run_id,)).fetchone()[
                0
            ]
            == original
        )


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
        from auth_helpers import login_owner

        login_owner(client)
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


def test_stream_wakes_immediately_when_runner_records_progress(tmp_path, monkeypatch):
    import threading
    import time

    services = app_services(tmp_path)
    allow_event = threading.Event()
    allow_finish = threading.Event()

    def enrich(progress):
        assert allow_event.wait(5)
        progress(
            "link_matched",
            {
                "label": "Tidal",
                "track_id": 1,
                "done": 1,
                "total": 2,
                "track": "Artist - Song",
                "outcome": "matched",
                "error": "",
            },
        )
        assert allow_finish.wait(5)
        return {"status": "done"}

    monkeypatch.setattr(services, "artwork_enrich", enrich)
    runner = Runner(services)
    initial = runner.submit("artwork-enrich", {})

    class Request:
        async def is_disconnected(self):
            return False

    received = []
    event_latency = None

    async def collect():
        nonlocal event_latency
        t0 = None
        async for message in events(runner, initial, 0, Request()):
            received.append(message)
            if len(received) == 1:
                t0 = time.monotonic()
                allow_event.set()
            elif "event: progress" in message and event_latency is None:
                event_latency = time.monotonic() - t0
                allow_finish.set()

    anyio.run(collect)
    assert event_latency is not None
    assert event_latency < 0.35
    assert any("event: progress" in m for m in received)
    assert "event: complete" in received[-1]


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


def test_concurrent_provider_stages_remain_distinct_after_restart(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    services = app_services(tmp_path)
    barrier = Barrier(2)

    def dig(progress):
        def check(kind):
            with stage(progress, f"enrichment:test:{kind}", f"Check Test {kind}") as task:
                barrier.wait(timeout=5)
                task.update(detail=f"Checked {kind}")

        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(check, ["links", "artwork"]))
        return {}

    monkeypatch.setattr(services, "sync", dig)
    result = Runner(services).run("sync", {})
    stages = {s["id"]: s for s in result["progress"]["stages"]}
    assert "enrichment" not in stages
    for kind in ("links", "artwork"):
        assert stages[f"enrichment:test:{kind}"]["status"] == "done"
        assert stages[f"enrichment:test:{kind}"]["detail"] == f"Checked {kind}"
    assert Runner(Services(services.config)).show(result["id"])["progress"] == result["progress"]
