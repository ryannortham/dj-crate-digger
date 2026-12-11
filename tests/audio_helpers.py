"""Private Linux audio output for real browser playback tests."""

import os
import shutil
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch


@contextmanager
def browser_audio():
    """Use a clocked null sink without touching the user's audio server or devices."""
    if sys.platform != "linux":
        yield
        return
    executable = shutil.which("pulseaudio")
    if executable is None:
        local = Path(__file__).resolve().parents[1] / ".local/browser-audio/bin/pulseaudio"
        if not os.access(local, os.X_OK):
            raise RuntimeError("Linux browser tests require PulseAudio. Run make browser-audio.")
        executable = str(local)
    with TemporaryDirectory(prefix="crate-audio-") as directory:
        root = Path(directory)
        for name in ("runtime", "state"):
            (root / name).mkdir(mode=0o700)
        address = str(root / "native")
        env = os.environ | {
            "PULSE_RUNTIME_PATH": str(root / "runtime"),
            "PULSE_STATE_PATH": str(root / "state"),
        }
        with (root / "pulse.log").open("w+") as log:
            process = subprocess.Popen(
                [
                    executable,
                    "--daemonize=no",
                    "--use-pid-file=no",
                    "--exit-idle-time=-1",
                    "--fail=yes",
                    "-n",
                    "-L",
                    "module-null-sink sink_name=crate_test",
                    "-L",
                    f"module-native-protocol-unix socket={address} auth-anonymous=1 auth-cookie-enabled=0",
                ],
                env=env,
                stdout=log,
                stderr=log,
            )
            try:
                deadline = time.monotonic() + 10
                while process.poll() is None and time.monotonic() < deadline:
                    with socket.socket(socket.AF_UNIX) as probe:
                        try:
                            probe.connect(address)
                            break
                        except OSError:
                            time.sleep(0.05)
                else:
                    log.seek(0)
                    raise RuntimeError("Private browser audio failed to start:\n" + log.read())
                with patch.dict(os.environ, {"PULSE_SERVER": "unix:" + address}):
                    yield
            finally:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
