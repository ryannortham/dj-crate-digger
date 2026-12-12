"""Publish only a tested image's Compose definition to Portainer's deployment branch."""

from __future__ import annotations

import argparse
import copy
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

BRANCH = "deploy"


def deployment(config: dict, image: str, revision: str) -> dict:
    """Keep Compose interpolation for Portainer, but fix the image to its registry digest."""
    if not re.fullmatch(r"ghcr\.io/[a-z0-9_.-]+/[a-z0-9_.-]+@sha256:[0-9a-f]{64}", image):
        raise ValueError("Deployment requires an immutable GHCR image digest.")
    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError("Deployment requires the full source commit.")
    result = copy.deepcopy(config)
    result.pop("name", None)
    service = result["services"]["crate-digger"]
    mounts = {v["target"]: v for v in service["volumes"]}
    for target in ("/config", "/data", "/music", "/rekordbox"):
        mount = mounts[target]
        if mount["type"] != "bind" or mount.get("bind", {}).get("create_host_path") is not False:
            raise ValueError("NAS deployment requires existing host directories for its data.")
    service.pop("build", None)
    service["image"] = image
    service["pull_policy"] = "always"
    service.setdefault("labels", {})["org.opencontainers.image.revision"] = revision
    # The NAS override uses bind mounts. Do not publish unused local-development volumes.
    result.pop("volumes", None)
    return result


def github(method: str, path: str, payload: dict | None = None):
    """Use the job-scoped GH_TOKEN without putting it in arguments or output."""
    cli = shutil.which("gh")
    if not cli:
        raise RuntimeError("The GitHub CLI is required to promote a deployment.")
    args = [cli, "api", "--method", method, path]
    if payload is not None:
        args.extend(["--input", "-"])
    completed = subprocess.run(  # noqa: S603 -- fixed CLI and argument arrays, no shell
        args,
        input=None if payload is None else json.dumps(payload),
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(completed.stdout)


def promote(config: dict, repository: str, revision: str, api=github) -> str:
    """Advance one generated branch, without modifying main or force-pushing history."""
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository):
        raise ValueError("A GitHub owner/repository is required.")
    if config["services"]["crate-digger"]["image"].split("@", 1)[0] != (
        "ghcr.io/" + repository.lower()
    ):
        raise ValueError("The image must belong to this repository.")
    base = f"repos/{repository}"

    def current():
        return api("GET", base + "/git/ref/heads/main")["object"]["sha"] == revision

    if not current():
        return "Skipped: main has advanced since this image was built."
    refs = api("GET", base + f"/git/matching-refs/heads/{BRANCH}")
    parent = next((r["object"]["sha"] for r in refs if r["ref"] == f"refs/heads/{BRANCH}"), None)
    content = json.dumps(config, indent=2) + "\n"  # JSON is also valid Compose YAML.
    blob = api("POST", base + "/git/blobs", {"content": content, "encoding": "utf-8"})
    tree = api(
        "POST",
        base + "/git/trees",
        {"tree": [{"path": "compose.yaml", "mode": "100644", "type": "blob", "sha": blob["sha"]}]},
    )
    if parent and api("GET", base + f"/git/commits/{parent}")["tree"]["sha"] == tree["sha"]:
        return "Already promoted; the deployment definition is unchanged."
    author = api("GET", base + f"/git/commits/{revision}")["author"]
    commit = api(
        "POST",
        base + "/git/commits",
        {
            "message": f"Deploy Crate Digger {revision}",
            "tree": tree["sha"],
            "parents": [parent] if parent else [],
            "author": author,
            "committer": author,
        },
    )
    # A newer source commit can arrive while the deployment objects are being prepared.
    if not current():
        return "Skipped: main advanced while the deployment was being prepared."
    if parent:
        api("PATCH", base + f"/git/refs/heads/{BRANCH}", {"sha": commit["sha"], "force": False})
    else:
        api("POST", base + "/git/refs", {"ref": f"refs/heads/{BRANCH}", "sha": commit["sha"]})
    return f"Promoted {revision} to {BRANCH}; Portainer will pick it up on its next poll."


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", help="tested registry image, including its sha256 digest")
    parser.add_argument("revision", help="full tested source commit")
    parser.add_argument("--publish", action="store_true", help="advance deploy using GH_TOKEN")
    args = parser.parse_args()
    config = deployment(json.load(sys.stdin), args.image, args.revision)
    if args.publish:
        if os.environ.get("GITHUB_REF") != "refs/heads/main":
            raise ValueError("Only a main-branch workflow may promote the NAS deployment.")
        result = promote(config, os.environ["GITHUB_REPOSITORY"], args.revision)
        print(result)
        if result.startswith("Promoted ") and (output := os.environ.get("GITHUB_OUTPUT")):
            with Path(output).open("a") as stream:
                print(f"promoted={args.image}", file=stream)
    else:
        print(json.dumps(config, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
