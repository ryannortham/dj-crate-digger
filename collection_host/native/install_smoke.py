"""Real bundled runtime lifecycle, disposable state, process supervisor (not launchd)."""

import json
import platform
import plistlib
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from uuid import uuid4

from collection_host.macos import install
from collection_host.state import State, verifier


class ProcessSupervisor:
    def __init__(self, agent):
        self.agent = agent
        self.process = None
        self.fail = False

    def stop(self):
        if self.process is not None:
            self.process.terminate()
            self.process.wait(timeout=15)
            self.process = None

    def start(self):
        args = plistlib.loads(self.agent.read_bytes())["ProgramArguments"]
        self.process = subprocess.Popen(args)

    def ready(self, directory):
        if self.fail:
            self.fail = False
            raise RuntimeError("injected replacement failure")
        config = json.loads((directory / "config.json").read_text())
        context = ssl.create_default_context(cafile=str(directory / "certificate.pem"))
        context.check_hostname = False
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=context)
        )
        identity = config["collections"][0]["collection_id"]
        request = urllib.request.Request(
            f"https://127.0.0.1:{config['port']}/v1/collections/{identity}/snapshot",
            headers={"Authorization": "Bearer install-smoke-only"},
        )
        deadline = time.monotonic() + 30
        while (remaining := deadline - time.monotonic()) > 0:
            if self.process.poll() is not None:
                raise RuntimeError("bundled service exited")
            try:
                with opener.open(request, timeout=min(10, remaining)) as response:
                    result = json.load(response)
                assert result["tracks"] == [] and result["history"] is None
                return
            except (urllib.error.URLError, TimeoutError):
                time.sleep(0.1)
        raise RuntimeError("bundled service unavailable")


def smoke(bundle):
    with tempfile.TemporaryDirectory(prefix="collection-host-install-smoke-") as directory:
        root = Path(directory)
        source = root / "bundle"
        shutil.copytree(bundle, source, symlinks=True)
        if not (source / "release.json").exists():
            (source / "release.json").write_text(
                json.dumps(
                    {"platform": "macos", "architecture": platform.machine(), "version": "smoke"}
                )
            )
        base, agent = root / "installation", root / "agents/fixture.plist"
        state = State(base / "state")
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        state.config.update(
            port=port,
            bind="127.0.0.1",
            collections=[
                {
                    "collection_id": str(uuid4()),
                    "reader": "fixture",
                    "label": "Disposable",
                    "tracks": [],
                }
            ],
        )
        state.config_path.write_text(json.dumps(state.config))
        state.data["connections"][verifier("install-smoke-only")] = {"revoked": False}
        state.save()
        before = {p.name: p.read_bytes() for p in state.directory.iterdir() if p.is_file()}
        supervisor = ProcessSupervisor(agent)
        try:
            install(base, agent, source, launcher=supervisor)
            first = (base / "runtime").resolve()
            install(base, agent, source, launcher=supervisor)
            assert (base / "runtime").resolve() != first
            supervisor.fail = True
            try:
                install(base, agent, source, launcher=supervisor)
            except RuntimeError as exc:
                assert str(exc) == "injected replacement failure"
            else:
                raise AssertionError("fault injection did not fail")
            supervisor.ready(state.directory)
            install(base, agent, rollback=True, launcher=supervisor)
            assert (base / "runtime").resolve() == first
            install(base, agent, uninstall=True, launcher=supervisor)
            assert not agent.exists()
            assert before == {
                p.name: p.read_bytes() for p in state.directory.iterdir() if p.is_file()
            }
            print("Bundled initial install/update/recovery/rollback/uninstall preserved identity")
            print("Process-supervisor fixture only; LaunchAgent GUI acceptance not exercised")
        finally:
            supervisor.stop()


if __name__ == "__main__":
    smoke(Path(sys.argv[1]).resolve())
