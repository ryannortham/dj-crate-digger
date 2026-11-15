"""The private audio server is cleaned up even when a browser test fails."""

import os
import socket
import sys
from contextlib import nullcontext
from pathlib import Path

import audio_helpers
import pytest


@pytest.mark.skipif(sys.platform != "linux", reason="Private PulseAudio is Linux-specific")
@pytest.mark.parametrize("interrupted", [False, True])
def test_private_audio_restores_environment_and_stops_daemon(monkeypatch, interrupted):
    monkeypatch.setenv("PULSE_SERVER", "untouched-owner-server")
    processes = []
    original = audio_helpers.subprocess.Popen

    def start(*args, **kwargs):
        process = original(*args, **kwargs)
        processes.append(process)
        return process

    monkeypatch.setattr(audio_helpers.subprocess, "Popen", start)
    expected = (
        pytest.raises(RuntimeError, match="fixture interruption") if interrupted else nullcontext()
    )
    with expected, audio_helpers.browser_audio():
        address = os.environ["PULSE_SERVER"].removeprefix("unix:")
        with socket.socket(socket.AF_UNIX) as probe:
            probe.connect(address)
        assert processes[0].poll() is None
        if interrupted:
            raise RuntimeError("fixture interruption")
    assert os.environ["PULSE_SERVER"] == "untouched-owner-server"
    assert processes[0].poll() is not None
    assert not Path(address).parent.exists()
