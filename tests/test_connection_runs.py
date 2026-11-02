"""Connection waits are isolated from other accounts and library work."""

import json
import threading

import pytest

from crate_digger.app.config import AppConfig
from crate_digger.app.connections import BusyError
from crate_digger.app.runner import Runner
from crate_digger.app.services import Services


def test_provider_logins_checks_and_library_work_are_independent(tmp_path, monkeypatch):
    services = Services(AppConfig(database={"path": tmp_path / "db"}))
    gates = {name: threading.Event() for name in ("tidal", "soundcloud")}
    arrived = {name: threading.Event() for name in gates}

    def login(name, progress):
        progress("login", {"message": f"Open https://login.test/{name} (code {name}-CODE)"})
        arrived[name].set()
        assert gates[name].wait(5)
        return {"logged_in": True}

    monkeypatch.setattr(services, "integrations_login", login)
    monkeypatch.setattr(
        services, "integrations_check", lambda kind, name, progress: {"status": "done"}
    )
    monkeypatch.setattr(services, "collection_sync", lambda progress: {"synced": True})
    runner = Runner(services)
    runs = {}
    try:
        for name in gates:
            runs[name] = runner.submit("integrations-login", {"name": name})
            assert arrived[name].wait(5)
        assert runner.current is None
        assert services.operation_lock.acquire(blocking=False)
        services.operation_lock.release()
        with pytest.raises(BusyError):
            runner.submit("integrations-login", {"name": "tidal"})
        with pytest.raises(BusyError):
            runner.run("integrations-check", {"kind": "provider", "name": "tidal"})
        with pytest.raises(BusyError):
            services.integrations_configure("provider", "tidal", "enabled", False)
        services.integrations_configure("provider", "beatport", "enabled", True)
        assert (
            runner.run("integrations-check", {"kind": "provider", "name": "beatport"})["status"]
            == "done"
        )
        assert runner.run("collection-sync", {})["status"] == "done"
        gates["tidal"].set()
        with services.connection_lock("tidal"):
            assert runner.show(runs["tidal"]["id"])["status"] == "done"
        assert runner.show(runs["soundcloud"]["id"])["status"] == "running"
        assert "soundcloud-CODE" in json.dumps(runner.show(runs["soundcloud"]["id"]))
        assert "soundcloud-CODE" not in json.dumps(services.runs_show(runs["soundcloud"]["id"]))
    finally:
        for gate in gates.values():
            gate.set()
        for name in runs:
            with services.connection_lock(name):
                pass


def test_connection_completion_does_not_clear_a_running_library_task(tmp_path, monkeypatch):
    services = Services(AppConfig(database={"path": tmp_path / "db"}))
    arrived, finish = threading.Event(), threading.Event()

    def sync(progress):
        arrived.set()
        assert finish.wait(5)
        return {}

    monkeypatch.setattr(services, "collection_sync", sync)
    monkeypatch.setattr(services, "integrations_login", lambda name, progress: {"logged_in": True})
    runner = Runner(services)
    run = runner.submit("collection-sync", {})
    try:
        assert arrived.wait(5)
        assert runner.run("integrations-login", {"name": "tidal"})["status"] == "done"
        assert runner.current == run["id"]
        with pytest.raises(BusyError):
            runner.submit("collection-sync", {})
    finally:
        finish.set()
        with services.operation_lock:
            pass
