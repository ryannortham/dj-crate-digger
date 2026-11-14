"""Per-user, transactional native installation. No source-library access."""

import fcntl
import json
import os
import platform
import plistlib
import shutil
import ssl
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from uuid import uuid4

from collection_host.state import atomic

LABEL = "com.collection-host.agent"


def run(*args):
    return subprocess.run(args, check=True, capture_output=True, timeout=60)


class LaunchAgent:
    def __init__(self, agent):
        self.agent = agent
        self.domain = f"gui/{os.getuid()}"

    def stop(self):
        result = subprocess.run(
            ["/bin/launchctl", "bootout", self.domain, str(self.agent)], capture_output=True
        )
        if result.returncode:
            # An absent job is fine; a job we could not stop is not.
            result = subprocess.run(
                ["/bin/launchctl", "print", f"{self.domain}/{LABEL}"], capture_output=True
            )
            if result.returncode == 0:
                raise RuntimeError("Could not stop existing LaunchAgent")

    def start(self):
        run("/bin/launchctl", "bootstrap", self.domain, str(self.agent))

    def ready(self, state):
        config = json.loads((state / "config.json").read_text())
        host = config["bind"]
        if host in ("0.0.0.0", "::"):
            host = "127.0.0.1" if host == "0.0.0.0" else "::1"
        if ":" in host:
            host = f"[{host}]"
        context = ssl.create_default_context(cafile=str(state / "certificate.pem"))
        context.check_hostname = False
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=context)
        )
        for _ in range(40):
            try:
                opener.open(f"https://{host}:{config['port']}/v1/collections", timeout=1).close()
            except urllib.error.HTTPError as exc:
                if exc.code == 401:
                    # Also require launchd to report a running process, not just a socket.
                    result = run("/bin/launchctl", "print", f"{self.domain}/{LABEL}")
                    if b"state = running" in result.stdout:
                        return
            except (OSError, urllib.error.URLError):
                pass
            time.sleep(0.25)
        raise RuntimeError("Replacement did not become ready")


def point(path, target):
    temporary = path.with_name(path.name + ".next")
    temporary.unlink(missing_ok=True)
    temporary.symlink_to(target)
    os.replace(temporary, path)


def validate(bundle, state):
    legacy = bundle.name.startswith("legacy-") and not (bundle / "release.json").exists()
    if not legacy:
        validate_metadata(bundle)
    validate_state(bundle, state, legacy=legacy)


def validate_metadata(bundle):
    metadata = json.loads((bundle / "release.json").read_text())
    if metadata["architecture"] != platform.machine() or metadata["platform"] != "macos":
        raise ValueError("Release architecture does not match this Mac")
    if not metadata["version"]:
        raise ValueError("Missing release version")


def validate_state(bundle, state, *, legacy=False):
    with tempfile.TemporaryDirectory(prefix="collection-host-preflight-") as directory:
        copied = Path(directory) / "state"
        if state.exists():
            shutil.copytree(state, copied)
            # Never manufacture replacement identities for an incomplete installation.
            for name in ("state.json", "config.json", "certificate.pem", "private-key.pem"):
                if not (copied / name).is_file():
                    raise ValueError("Installed state is incomplete; restore its backup")
        run(
            str(bundle / "collection-host"),
            "--state",
            str(copied),
            "diagnostics" if legacy else "validate-runtime",
        )


def recover(base, agent, launcher):
    journal = base / "install-transaction.json"
    if not journal.exists():
        return
    saved = json.loads(journal.read_text())
    launcher.stop()
    runtime = base / "runtime"
    if saved["old"]:
        old = Path(saved["old"])
        if runtime.is_dir() and not runtime.is_symlink():
            # Interrupted legacy directory-to-symlink conversion.
            runtime.rename(old)
        point(runtime, old)
    elif runtime.is_symlink():
        runtime.unlink()
    if saved["agent"]:
        atomic(agent, bytes.fromhex(saved["agent"]))
        launcher.start()
        launcher.ready(base / "state")
    else:
        agent.unlink(missing_ok=True)
    journal.unlink()


def install(base, agent, bundle=None, *, rollback=False, uninstall=False, launcher=None):
    """Caller checks platform/user. Launcher injection is solely for disposable tests."""
    base.mkdir(parents=True, exist_ok=True, mode=0o700)
    base.chmod(0o700)
    agent.parent.mkdir(parents=True, exist_ok=True)
    launcher = launcher or LaunchAgent(agent)
    with (base / "install.lock").open("a+b") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        recover(base, agent, launcher)
        runtime = base / "runtime"
        previous = base / "runtime.previous"
        if uninstall:
            launcher.stop()
            agent.unlink(missing_ok=True)
            for path in (runtime, previous):
                if path.is_symlink():
                    path.unlink()
                elif path.exists():
                    shutil.rmtree(path)
            shutil.rmtree(base / "releases", ignore_errors=True)
            return
        if runtime.exists() and not (base / "state").is_dir():
            raise ValueError("Installed state is missing; restore its backup")
        if not rollback and bundle is None:
            raise ValueError("Installation requires --bundle")
        releases = base / "releases"
        releases.mkdir(exist_ok=True, mode=0o700)
        if rollback:
            if not previous.is_symlink():
                raise ValueError("No previous release available")
            staged = previous.resolve(strict=True)
        else:
            staged = releases / str(uuid4())
            shutil.copytree(bundle, staged, symlinks=True)
        try:
            validate(staged, base / "state")
        except BaseException:
            if not rollback:
                shutil.rmtree(staged)
            raise
        old = str(runtime.resolve()) if runtime.exists() else None
        legacy = runtime.exists() and not runtime.is_symlink()
        if legacy:
            old = str(releases / ("legacy-" + str(uuid4())))
        journal = base / "install-transaction.json"
        atomic(
            journal,
            json.dumps(
                {"old": old, "agent": agent.read_bytes().hex() if agent.exists() else None}
            ).encode(),
        )
        try:
            launcher.stop()
            if legacy:
                runtime.rename(old)
            point(runtime, staged)
            run(str(runtime / "collection-host"), "--state", str(base / "state"), "init")
            atomic(
                agent,
                plistlib.dumps(
                    {
                        "Label": LABEL,
                        "ProgramArguments": [
                            str(runtime / "collection-host"),
                            "--state",
                            str(base / "state"),
                            "serve",
                        ],
                        "RunAtLoad": True,
                        "KeepAlive": True,
                        "ThrottleInterval": 10,
                        "Umask": 0o077,
                    }
                ),
            )
            launcher.start()
            launcher.ready(base / "state")
        except BaseException:
            # Leave journal intact if recovery itself fails; next invocation retries it.
            recover(base, agent, launcher)
            raise
        if old:
            if previous.exists() and not previous.is_symlink():
                # Preserve legacy installer backup, never delete an uninspected runtime.
                previous.rename(releases / ("legacy-backup-" + str(uuid4())))
            point(previous, old)
        journal.unlink()


def main(action, bundle, pairing_file):
    if platform.system() != "Darwin" or os.getuid() == 0:
        raise ValueError("Run as the logged-in macOS user, without sudo")
    os.umask(0o077)
    base = Path.home() / "Library/Application Support/CollectionHost"
    agent = Path.home() / "Library/LaunchAgents" / (LABEL + ".plist")
    install(
        base,
        agent,
        bundle,
        rollback=action == "macos-rollback",
        uninstall=action == "macos-uninstall",
    )
    if pairing_file is not None and action == "macos-install":
        # Pair only after installation commits; pairing errors must not roll back the service.
        subprocess.run(
            [str(base / "runtime/collection-host"), "pair", "--pairing-file", str(pairing_file)],
            check=True,
        )
    print("Completed. State, host/library IDs and TLS identity retained.")
