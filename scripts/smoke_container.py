"""Exercise a built image with disposable volumes; never use live credentials or music."""

import argparse
import hashlib
import json
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path
from uuid import uuid4

# Smoke-test assertions intentionally fail the CI job.
# ruff: noqa: S101

ENGINE = shutil.which("docker")


def docker(*args, input_text: str | None = None):
    if not ENGINE:
        raise RuntimeError("Docker CLI is required for the container smoke test")
    return subprocess.check_output(  # noqa: S603 - Fixed container CLI and structured arguments.
        [ENGINE, *args], text=True, input=input_text, stderr=subprocess.STDOUT
    ).strip()


def request(port, path, token, method="GET", data=None):
    headers = {"Authorization": "Bearer " + token, "Content-Type": "application/json"}
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}",
        headers=headers,
        method=method,
        data=None if data is None else json.dumps(data).encode(),
    )
    with urllib.request.urlopen(req, timeout=15) as response:  # noqa: S310 - Fixed loopback HTTP endpoint.
        return json.load(response)


def launch(image, name, volumes, *, managed=False):
    args = [
        "run",
        "--detach",
        "--init",
        "--name",
        name,
        "--shm-size",
        "1g",
        "--security-opt",
        "no-new-privileges:true",
    ]
    args += ["--publish", "127.0.0.1::8000"]
    for target, source in volumes.items():
        args += ["--volume", f"{source}:/{target}"]
    if managed:
        args += ["--env", "CRATE_DIGGER_OPENAI_API_KEY=container-smoke-fixture"]
    docker(*args, image)
    port = docker("port", name, "8000/tcp").splitlines()[0].rsplit(":", 1)[1]
    for _ in range(120):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=1) as response:
                if response.status == 200:
                    return port
        except (OSError, urllib.error.URLError):
            if docker("inspect", "--format", "{{.State.Running}}", name) != "true":
                raise RuntimeError(docker("logs", name)) from None
            time.sleep(0.5)
    raise RuntimeError("Container did not become healthy")


def check_installers(port, session, token, *, required=False):
    origin = f"http://127.0.0.1:{port}/api/collection-hosts"
    headers = {"Cookie": "crate-digger-session=" + session}
    with urllib.request.urlopen(
        urllib.request.Request(origin, headers=headers), timeout=15
    ) as response:
        platforms = json.load(response)["installers"]
    if required:
        assert set(platforms) == {"macos-arm64"}, platforms
    for platform in platforms:
        url = origin + "/installers/" + platform
        for denied in ({}, {"Authorization": "Bearer " + token}):
            try:
                urllib.request.urlopen(urllib.request.Request(url, headers=denied), timeout=15)  # noqa: S310 - Fixed disposable loopback endpoint.
            except urllib.error.HTTPError as error:
                assert error.code == 401
            else:
                raise AssertionError("Native package accessible without an owner session")
        with urllib.request.urlopen(  # noqa: S310 - Fixed disposable loopback endpoint.
            urllib.request.Request(url + "?checksum=true", headers=headers),  # noqa: S310
            timeout=15,
        ) as response:
            expected = response.read().decode().split()[0]
        digest = hashlib.sha256()
        with urllib.request.urlopen(  # noqa: S310 - Fixed disposable loopback endpoint.
            urllib.request.Request(url, headers=headers),  # noqa: S310
            timeout=60,
        ) as response:
            assert response.headers["Cache-Control"] == "no-store"
            while chunk := response.read(1024 * 1024):
                digest.update(chunk)
        assert digest.hexdigest() == expected, platform
    print(f"Owner-only native downloads verified: {len(platforms)} packages")


def check(image, *, require_native_installers=False):
    prefix = "crate-digger-smoke-" + uuid4().hex[:10]
    names = [prefix + "-first", prefix + "-replacement", prefix + "-missing"]
    volumes = {key: prefix + "-" + key for key in ("config", "data", "music")}
    empty = prefix + "-empty"
    for volume in [*volumes.values(), empty]:
        docker("volume", "create", volume)
    try:
        port = launch(image, names[0], volumes)
        assert docker("exec", names[0], "id", "-u") != "0"
        token = docker("exec", names[0], "cat", "/data/crate_digger.db.api-key")
        # Explicit operator claim through the same persisted owner store; no live credentials.
        owner = json.loads(
            docker(
                "exec",
                "-i",
                names[0],
                "python",
                "-",
                input_text="""
import json, secrets
from crate_digger.app.config import load_config
from crate_digger.app.services import Services
from crate_digger.app.auth import OwnerAuth
s = Services(load_config())
auth = OwnerAuth(s.db)
password = secrets.token_urlsafe(32)
auth.setup(auth.setup_code(), 'smoke-owner', password)
print(json.dumps({'session': auth.login(True, 'smoke-owner', password)}))
""",
            )
        )
        assert request(port, "/api/status", token)["setup"]["needed"]
        request(port, "/api/settings", token, "PATCH", {"freshness_weight": 1.7})
        request(
            port,
            "/api/integrations/downloader/streamrip",
            token,
            "PATCH",
            {"field": "quality", "value": 2},
        )
        # Real Beets/ffmpeg with generated audio; no provider requests or real media.
        fixture = Path(__file__).with_name("smoke_acquisition.py")
        docker(
            "exec", "-i", names[0], "python", "-", input_text=fixture.read_text(encoding="utf-8")
        )
        browser = """from tempfile import TemporaryDirectory
from pathlib import Path
from playwright.sync_api import sync_playwright
from crate_digger.integrations.browser import BrowserConfig, launch
with TemporaryDirectory() as directory, sync_playwright() as p:
    context = launch(p, BrowserConfig(), Path(directory))
    try:
        context.new_page().goto('about:blank')
    finally:
        context.close()
"""
        docker("exec", names[0], "python", "-c", browser)
        held_run = docker(
            "exec",
            names[0],
            "python",
            "-c",
            """from crate_digger.app.config import load_config
from crate_digger.app.services import Services
s = Services(load_config())
with s.db.connect() as c:
    print(s.db.runs.start(c, 'container-smoke', {}))
""",
        )
        # Leave the run unfinished for restart recovery. An idle SSE client
        # otherwise keeps the server draining for its full shutdown timeout.
        with urllib.request.urlopen(
            urllib.request.Request(
                f"http://127.0.0.1:{port}/api/runs/{held_run}/events",
                headers={"Authorization": "Bearer " + token},
            ),
            timeout=30,
        ) as stream:
            assert stream.readline().startswith(b"id: ")
            assert stream.readline().strip() == b"event: snapshot"
        docker("stop", "--time", "60", names[0])
        exit_code = docker("inspect", "--format", "{{.State.ExitCode}}", names[0])
        assert exit_code in ("0", "143"), f"Shutdown exited {exit_code}: {docker('logs', names[0])}"
        docker("rm", names[0])
        port = launch(image, names[1], volumes, managed=True)
        assert docker("exec", names[1], "cat", "/data/crate_digger.db.api-key") == token
        assert request(port, "/api/settings", token)["freshness_weight"] == 1.7
        browser = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/status",
            headers={"Cookie": "crate-digger-session=" + owner["session"]},
        )
        with urllib.request.urlopen(browser, timeout=15) as response:  # noqa: S310 - Fixed disposable loopback endpoint.
            assert response.status == 200

        check_installers(port, owner["session"], token, required=require_native_installers)

        assert request(port, "/api/runs/" + held_run, token)["status"] == "failed"
        integrations = request(port, "/api/integrations", token)
        downloader = next(row for row in integrations if row["kind"] == "downloader")
        assert (
            next(field for field in downloader["fields"] if field["key"] == "quality")["value"] == 2
        )
        judge = next(row for row in integrations if row["kind"] == "judge")
        assert next(field for field in judge["fields"] if field["type"] == "password")["readonly"]
        try:
            request(
                port,
                "/api/integrations/judge/" + judge["name"],
                token,
                "PATCH",
                {"field": "api_key", "value": "ignored-fixture"},
            )
        except urllib.error.HTTPError as error:
            assert error.code == 422
        else:
            raise AssertionError("Managed credential was editable")
        docker("stop", "--time", "60", names[1])
        docker("rm", names[1])
        broken = volumes | {"data": empty}
        try:
            launch(image, names[2], broken)
        except RuntimeError as error:
            assert "saved installation's data is missing" in str(error)
        else:
            raise AssertionError("Missing data volume silently created a fresh installation")
        docker(
            "run",
            "--rm",
            "--entrypoint",
            "sh",
            "--volume",
            empty + ":/check",
            image,
            "-c",
            "test ! -e /check/crate_digger.db",
        )
        print(
            "Container verified: cold start, non-root browser/audio, persisted settings/token, managed secrets and missing-volume protection."
        )
    finally:
        for name in names:
            subprocess.run(  # noqa: S603 - Disposable, explicitly named smoke containers.
                [ENGINE or "docker", "rm", "--force", name], capture_output=True, check=False
            )
        docker("volume", "rm", *volumes.values(), empty)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", help="Already built image to test")
    parser.add_argument("--require-native-installers", action="store_true")
    args = parser.parse_args()
    check(args.image, require_native_installers=args.require_native_installers)
