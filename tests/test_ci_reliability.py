"""Keep the CI report honest and package setup confined to hosted workers."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from scripts.ci_reliability import report

ROOT = Path(__file__).resolve().parents[1]


def test_first_attempt_report():
    def run(number, result, attempt=1):
        return dict(
            id=number,
            conclusion=result,
            run_attempt=attempt,
            head_sha="abc123456",
            html_url=f"https://example.org/{number}",
        )

    pushes = "workflows/ci.yaml/runs?branch=main&event=push&status=completed&per_page=30"
    runs = [run(1, "success"), run(2, "success", 3), run(3, "failure", 2), run(4, "cancelled")]
    responses = {
        pushes: {"workflow_runs": runs},
        "runs/2/attempts/1": run(2, "failure"),
        "runs/3/attempts/1": run(3, "timed_out"),
    }
    summary = report(responses.__getitem__)
    assert "1/3 (33.3%)" in summary and "Cancelled first attempts excluded: 1" in summary
    assert "First-attempt failures: 2. Passing after a rerun: 1" in summary
    assert "https://example.org/2/attempts/1) | failure | success | 3 |" in summary
    assert "timed_out | failure | 2 |" in summary
    responses["runs/2/attempts/1"] = runs[1]
    with pytest.raises(ValueError, match="Missing first attempt"):
        report(responses.__getitem__)
    runs[:] = [run(5, "cancelled")]
    assert "No eligible runs" in report(responses.__getitem__)


def test_ci_workflows():
    workflow = yaml.safe_load((ROOT / ".github/workflows/ci-reliability.yaml").read_text())
    assert workflow["permissions"] == {"contents": "read", "actions": "read"}
    for path in (".github/workflows/tests.yaml", ".github/actions/build-image/action.yaml"):
        config = yaml.safe_load((ROOT / path).read_text())
        jobs = (
            [config["jobs"][name] for name in ("backend-tests", "browser-tests")]
            if "jobs" in config
            else [config["runs"]]
        )
        for job in jobs:
            (setup,) = [step for step in job["steps"] if "scripts/ci_apt.sh" in step.get("run", "")]
            assert setup["env"]["CI_RUNNER_ENVIRONMENT"] == "${{ runner.environment }}"


def test_hosted_test_dependencies(tmp_path):
    """Run the workflow setup with stand-ins for network and privileged commands."""
    bash = shutil.which("bash")
    assert bash
    for tool in ("sudo", "uv"):
        stub = tmp_path / tool
        stub.write_text('#!/bin/bash\necho "$@"\nif [[ $1 == tee ]]; then cat >/dev/null; fi\n')
        stub.chmod(0o700)
    jobs = yaml.safe_load((ROOT / ".github/workflows/tests.yaml").read_text())["jobs"]
    for suite in ("backend", "browser"):
        job = jobs[f"{suite}-tests"]
        setup = next(step for step in job["steps"] if step["name"] == "Install test dependencies")
        assert setup["if"] == "env.TEST_SUITE == 'browser' || matrix.area == 'Application services'"
        for area in job["strategy"]["matrix"]["area"]:
            if suite == "backend" and area != "Application services":
                continue
            result = subprocess.run(
                [bash, "-eo", "pipefail", "-c", setup["run"]],
                cwd=ROOT,
                capture_output=True,
                text=True,
                check=True,
                env=dict(
                    os.environ,
                    PATH=f"{tmp_path}:{os.environ['PATH']}",
                    GITHUB_ACTIONS="true",
                    CI_RUNNER_ENVIRONMENT="github-hosted",
                    TEST_SUITE=suite,
                    AREA=area,
                ),
            )
            commands = result.stdout.splitlines()
            assert ("apt-get update" in commands) == (suite == "backend")
            assert "pulseaudio" in commands[-1]
            assert ("ffmpeg" in commands[-1]) == (area in {"Application services", "Playback"})
            if suite == "browser":
                assert "--with-deps --only-shell chromium" in commands[-2]
                assert ("firefox" in commands[-2]) == (area in {"Playback", "Layout and motion"})


def test_ubuntu_setup_stops_on_errors(tmp_path):
    sudo = tmp_path / "sudo"
    sudo.write_text("""#!/bin/bash
echo "$@"
if [[ $1 == tee ]]; then cat >config; fi
if [[ $2 == update ]]; then exit "$UPDATE_STATUS"; fi
""")
    sudo.chmod(0o700)
    bash = shutil.which("bash")
    assert bash

    def setup(runner, status):
        return subprocess.run(
            [bash, ROOT / "scripts/ci_apt.sh", "ffmpeg", "pulseaudio"],
            cwd=tmp_path,
            capture_output=True,
            text=True,
            check=False,
            env=dict(
                os.environ,
                GITHUB_ACTIONS="true",
                CI_RUNNER_ENVIRONMENT=runner,
                PATH=f"{tmp_path}:{os.environ['PATH']}",
                UPDATE_STATUS=str(status),
            ),
        )

    assert setup("self-hosted", 0).returncode == 1
    assert not (tmp_path / "config").exists()
    failed = setup("github-hosted", 100)
    assert failed.returncode == 100 and "apt-get install" not in failed.stdout
    config = (tmp_path / "config").read_text()
    assert 'sourcelist "/etc/apt/sources.list.d/ubuntu.sources"' in config
    assert 'sourceparts ""' in config and 'Acquire::Retries "3"' in config
    assert 'APT::Update::Error-Mode "any"' in config
    success = setup("github-hosted", 0)
    assert success.returncode == 0
    assert "apt-get install -y --no-install-recommends ffmpeg pulseaudio" in success.stdout
