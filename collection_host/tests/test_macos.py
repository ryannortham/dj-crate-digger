"""Installer fault injection uses disposable state and never calls launchctl."""

import importlib.util
import json
import platform
import stat
import subprocess
import zipfile
from pathlib import Path

import pytest

pytest.importorskip("fcntl")
from collection_host import macos
from collection_host.state import State


class Launcher:
    def __init__(self):
        self.events = []
        self.fail = False

    def stop(self):
        self.events.append("stop")

    def start(self):
        self.events.append("start")

    def ready(self, state):
        self.events.append("ready")
        if self.fail:
            self.fail = False
            raise RuntimeError("new runtime failed")


@pytest.fixture
def setup(tmp_path, monkeypatch):
    base = tmp_path / "Application Support/CollectionHost"
    agent = tmp_path / "LaunchAgents/host.plist"
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    (bundle / "collection-host").write_text("fixture runtime")
    (bundle / "release.json").write_text(
        json.dumps({"architecture": platform.machine(), "platform": "macos", "version": "test"})
    )
    launcher = Launcher()

    def run(*args):
        assert args[-1] in ("init", "validate-runtime", "diagnostics")
        State(args[2])
        return subprocess.CompletedProcess(args, 0)

    monkeypatch.setattr(macos, "run", run)
    return base, agent, bundle, launcher


def snapshot(base):
    return {p.name: p.read_bytes() for p in (base / "state").iterdir() if p.is_file()}


def test_install_update_rollback_uninstall_preserve_identity(setup):
    base, agent, bundle, launcher = setup
    macos.install(base, agent, bundle, launcher=launcher)
    first = (base / "runtime").resolve()
    identity = snapshot(base)
    macos.install(base, agent, bundle, launcher=launcher)
    second = (base / "runtime").resolve()
    assert second != first
    assert (base / "runtime.previous").resolve() == first
    assert snapshot(base) == identity
    macos.install(base, agent, rollback=True, launcher=launcher)
    assert (base / "runtime").resolve() == first
    assert (base / "runtime.previous").resolve() == second
    macos.install(base, agent, uninstall=True, launcher=launcher)
    assert not agent.exists() and not (base / "runtime").exists()
    assert snapshot(base) == identity
    macos.install(base, agent, bundle, launcher=launcher)
    assert snapshot(base) == identity


def test_failed_preflight_never_stops_old_service(setup, monkeypatch):
    base, agent, bundle, launcher = setup
    macos.install(base, agent, bundle, launcher=launcher)
    old = (base / "runtime").resolve()
    identity = snapshot(base)
    launcher.events.clear()

    def fail(*args):
        raise RuntimeError("missing dependency")

    monkeypatch.setattr(macos, "run", fail)
    with pytest.raises(RuntimeError):
        macos.install(base, agent, bundle, launcher=launcher)
    assert not launcher.events
    assert (base / "runtime").resolve() == old
    assert snapshot(base) == identity


def test_failed_start_recovers_runtime_plist_and_state(setup):
    base, agent, bundle, launcher = setup
    macos.install(base, agent, bundle, launcher=launcher)
    old, plist, identity = (base / "runtime").resolve(), agent.read_bytes(), snapshot(base)
    launcher.fail = True
    with pytest.raises(RuntimeError):
        macos.install(base, agent, bundle, launcher=launcher)
    assert (base / "runtime").resolve() == old
    assert agent.read_bytes() == plist and snapshot(base) == identity
    assert launcher.events[-3:] == ["stop", "start", "ready"]
    assert not (base / "install-transaction.json").exists()


def test_incomplete_identity_and_wrong_architecture_fail_before_stop(setup):
    base, agent, bundle, launcher = setup
    macos.install(base, agent, bundle, launcher=launcher)
    (base / "state/private-key.pem").unlink()
    launcher.events.clear()
    with pytest.raises(ValueError, match="incomplete"):
        macos.install(base, agent, bundle, launcher=launcher)
    assert not launcher.events
    (bundle / "release.json").write_text(json.dumps({"architecture": "wrong"}))
    with pytest.raises(ValueError, match="architecture"):
        macos.install(base, agent, bundle, launcher=launcher)
    assert not launcher.events


def test_interrupted_activation_recovered_before_retry(setup):
    base, agent, bundle, launcher = setup
    macos.install(base, agent, bundle, launcher=launcher)
    old, plist, identity = (base / "runtime").resolve(), agent.read_bytes(), snapshot(base)
    (base / "install-transaction.json").write_text(
        json.dumps({"old": str(old), "agent": plist.hex()})
    )
    macos.point(base / "runtime", base / "releases/nonexistent")
    macos.recover(base, agent, launcher)
    assert (base / "runtime").resolve() == old
    assert snapshot(base) == identity


def test_legacy_directory_migration(setup):
    base, agent, bundle, launcher = setup
    (base / "runtime").mkdir(parents=True)
    (base / "runtime/collection-host").write_text("old executable")
    state = State(base / "state")
    before = snapshot(base)
    agent.parent.mkdir()
    agent.write_bytes(b"old plist")
    macos.install(base, agent, bundle, launcher=launcher)
    assert (base / "runtime.previous/collection-host").read_text() == "old executable"
    assert snapshot(base) == before and state.path.exists()
    macos.install(base, agent, rollback=True, launcher=launcher)
    assert (base / "runtime/collection-host").read_text() == "old executable"
    assert snapshot(base) == before


def test_archive_is_repeatable_and_preserves_links_modes(tmp_path):
    module_path = Path(__file__).parents[1] / "native/release.py"
    spec = importlib.util.spec_from_file_location("release", module_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    tree = tmp_path / "tree"
    tree.mkdir()
    command = tree / "Install.command"
    command.write_text("#!/bin/bash\n")
    command.chmod(0o755)
    (tree / "link").symlink_to("Install.command")
    first, second = tmp_path / "one.zip", tmp_path / "two.zip"
    module.archive_tree(tree, first)
    module.archive_tree(tree, second)
    assert first.read_bytes() == second.read_bytes()
    with zipfile.ZipFile(first) as archive:
        assert archive.getinfo("Install.command").external_attr >> 16 == stat.S_IFREG | 0o755
        assert archive.getinfo("link").external_attr >> 16 == stat.S_IFLNK | 0o777
        assert archive.read("link") == b"Install.command"
    assert first.with_suffix(".zip.sha256").read_text().endswith("  one.zip\n")


def test_failed_first_install_retains_identity_for_retry(setup):
    base, agent, bundle, launcher = setup
    launcher.fail = True
    with pytest.raises(RuntimeError):
        macos.install(base, agent, bundle, launcher=launcher)
    assert not agent.exists() and not (base / "runtime").exists()
    before = snapshot(base)
    macos.install(base, agent, bundle, launcher=launcher)
    assert snapshot(base) == before


def test_missing_state_fails_closed_on_upgrade(setup):
    base, agent, bundle, launcher = setup
    macos.install(base, agent, bundle, launcher=launcher)
    (base / "state").rename(base / "state-backup")
    launcher.events.clear()
    with pytest.raises(ValueError, match="state is missing"):
        macos.install(base, agent, bundle, launcher=launcher)
    assert not launcher.events and not (base / "state").exists()
