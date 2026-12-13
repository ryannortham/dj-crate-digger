"""Report wall time to promotion and unweighted runner minutes for a GitHub run."""

import argparse
import json
import shutil
import subprocess
from datetime import datetime

# GitHub returns display names only. Keep historical runs comparable.
PUBLISH = {"Publish Docker image", "publish"}
DEPLOY = {"Update deployment branch", "deployment"}


def timestamp(value: str) -> int:
    return int(datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp())


def seconds(item: dict) -> int:
    return timestamp(item["completed_at"]) - timestamp(item["started_at"])


def report(run: dict, jobs: list[dict]) -> bool:
    print(run["html_url"], run["head_sha"])
    # Older main runs included skipped jobs for other triggers.
    jobs = [
        job
        for job in jobs
        if not (
            job["name"] in {"Publish Mac installers", "Test Docker image"}
            and job["conclusion"] == "skipped"
        )
    ]
    if run["run_attempt"] != 1 or any(not job["completed_at"] for job in jobs):
        print("Use a finished first attempt for reproducible runner minutes.")
        return False
    created = timestamp(run["created_at"])
    print(f"Created {run['created_at']}. Runner minutes: {sum(map(seconds, jobs)) / 60:.2f}")
    for job in sorted(jobs, key=lambda j: j["started_at"]):
        offset = timestamp(job["started_at"]) - created
        print(f"+{offset:4}s {seconds(job):4}s {job['name']} ({job['conclusion']})")
        if job["name"] in PUBLISH | DEPLOY or job["name"].startswith(
            (
                "Test Docker image",
                "Mac / ",
                "Build / ",
                "Mac installers / ",
                "Collection Host for Mac · ",
                "Build server runtime",
                "Package Docker image",
                "Smoke-test container",
                "Build Mac installer · ",
                "Build Docker image",
                "native ",
                "image",
            )
        ):
            for step in job["steps"]:
                if step["conclusion"] == "success":
                    print(f"       {seconds(step):4}s   {step['name']}")
    if (
        run["event"] != "push"
        or run["head_branch"] != "main"
        or run["conclusion"] != "success"
        or any(job["conclusion"] != "success" for job in jobs)
    ):
        print("Only a successful main push qualifies.")
        return False
    gates = [job for job in jobs if job["name"] not in PUBLISH | DEPLOY]
    publication = next((job for job in jobs if job["name"] in PUBLISH), None)
    deployment = next((job for job in jobs if job["name"] in DEPLOY), None)
    if not gates or not publication or not deployment:
        print("Missing release jobs.")
        return False
    last = max(gates, key=lambda job: job["completed_at"])
    for job, ready in (
        (last, created),
        (publication, timestamp(last["completed_at"])),
        (deployment, timestamp(publication["completed_at"])),
    ):
        wait = timestamp(job["started_at"]) - ready
        print(f"{job['name']}: {wait}s before start, {seconds(job)}s running")
    successful = {
        step["name"]: step for step in deployment["steps"] if step["conclusion"] == "success"
    }
    promoted = successful.get("Update deploy branch") or successful.get(
        "Promote tested image for Portainer polling"
    )
    if (
        not promoted
        or not {"Record promoted image", "Record completed promotion"} & successful.keys()
    ):
        print("No confirmed deployment branch update.")
        return False
    elapsed = timestamp(promoted["completed_at"]) - created
    print(f"Through promotion: {elapsed}s. Difference from 120s: {elapsed - 120:+}s.")
    return elapsed <= 300


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id", type=int)
    args = parser.parse_args()
    cli = shutil.which("gh")
    if not cli:
        raise SystemExit("Install GitHub CLI and authenticate for read access.")

    def fetch(path):
        return json.loads(subprocess.check_output([cli, "api", path]))  # noqa: S603 - GitHub CLI, fixed API path

    base = "repos/{owner}/{repo}/actions/runs/" + str(args.run_id)
    run = fetch(base)
    response = fetch(f"{base}/attempts/{run['run_attempt']}/jobs?per_page=100")
    if response["total_count"] != len(response["jobs"]):
        raise SystemExit("Incomplete job list. Check the workflow matrix size.")
    return 0 if report(run, response["jobs"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
