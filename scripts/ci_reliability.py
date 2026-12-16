"""Report original CI outcomes for the latest 30 completed main pushes."""

import json
import shutil
import subprocess


def report(fetch) -> str:
    runs = fetch("workflows/ci.yaml/runs?branch=main&event=push&status=completed&per_page=30")[
        "workflow_runs"
    ]
    passed = cancelled = recovered = 0
    failures = []
    for run in runs:
        first = run
        if run["run_attempt"] > 1:
            first = fetch(f"runs/{run['id']}/attempts/1")
        if first["run_attempt"] != 1 or first["id"] != run["id"] or not first["conclusion"]:
            raise ValueError(f"Missing first attempt for run {run['id']}")
        if first["conclusion"] == "cancelled":
            cancelled += 1
        elif first["conclusion"] == "success":
            passed += 1
        else:
            recovered += run["conclusion"] == "success"
            failures.append(
                f"| [{run['head_sha'][:7]}]({run['html_url']}/attempts/1) "
                f"| {first['conclusion']} | {run['conclusion']} | {run['run_attempt']} |"
            )

    counted = passed + len(failures)
    rate = f"{passed}/{counted} ({passed / counted:.1%})" if counted else "No eligible runs"
    lines = [
        f"## First-attempt pass rate on main — {rate}",
        "",
        f"Completed pushes in this window: {len(runs)}. Cancelled first attempts excluded: {cancelled}.",
        f"First-attempt failures: {len(failures)}. Passing after a rerun: {recovered}.",
    ]
    if failures:
        lines.extend(
            [
                "",
                "| Original run | First result | Latest result | Attempts |",
                "| --- | --- | --- | ---: |",
                *failures,
            ]
        )
    return "\n".join(lines)


def main() -> None:
    cli = shutil.which("gh")
    if not cli:
        raise SystemExit("Install GitHub CLI and authenticate for Actions read access.")

    def fetch(path):
        endpoint = "repos/{owner}/{repo}/actions/" + path
        return json.loads(subprocess.check_output([cli, "api", endpoint]))  # noqa: S603 - fixed GitHub API paths

    print(report(fetch))


if __name__ == "__main__":
    main()
