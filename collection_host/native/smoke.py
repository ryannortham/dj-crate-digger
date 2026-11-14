"""Exercise an unpacked runtime on disposable state, without a native DJ library."""

import json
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

from collection_host.state import verifier


def smoke(executable):
    with tempfile.TemporaryDirectory(prefix="host-bundle-smoke-") as directory:
        base = Path(directory)
        command = [str(Path(executable).resolve()), "--state", directory]
        subprocess.run([*command, "init"], check=True)
        config = json.loads((base / "config.json").read_text())
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        key = str(uuid4())
        config.update(
            port=port,
            collections=[
                {"collection_id": key, "reader": "fixture", "label": "Bundle fixture", "tracks": []}
            ],
        )
        (base / "config.json").write_text(json.dumps(config))
        state = json.loads((base / "state.json").read_text())
        state["connections"][verifier("smoke-only")] = {"revoked": False}
        (base / "state.json").write_text(json.dumps(state))
        process = subprocess.Popen([*command, "serve"])
        try:
            context = ssl.create_default_context(cafile=str(base / "certificate.pem"))
            context.check_hostname = False
            opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=context))
            request = urllib.request.Request(
                f"https://127.0.0.1:{port}/v1/collections/{key}/snapshot",
                headers={"Authorization": "Bearer smoke-only"},
            )
            for _ in range(50):
                try:
                    with opener.open(request, timeout=10) as response:
                        snapshot = json.load(response)
                    assert snapshot["tracks"] == [] and snapshot["history"] is None
                    print("Bundled HTTPS and spawned capture passed")
                    return
                except urllib.error.URLError:
                    if process.poll() is not None:
                        raise RuntimeError("bundled listener exited") from None
                    time.sleep(0.1)
            raise RuntimeError("bundled listener unavailable")
        finally:
            process.terminate()
            process.wait(timeout=10)


if __name__ == "__main__":
    smoke(sys.argv[1])
