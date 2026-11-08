"""Deployment promotion can be checked on a plain hosted runner without dependencies."""

import copy
import json
import unittest
from pathlib import Path
from runpy import run_path

PROMOTION = run_path(str(Path(__file__).resolve().parents[1] / "scripts/promote_deployment.py"))
deployment = PROMOTION["deployment"]
promote = PROMOTION["promote"]
REVISION = "a" * 40
PARENT = "b" * 40
IMAGE = "ghcr.io/ryannortham/dj-crate-digger@sha256:" + "c" * 64


def compose():
    return {
        "name": "checkout-directory",
        "services": {
            "crate-digger": {
                "image": "${CRATE_DIGGER_IMAGE:-local/crate-digger:latest}",
                "build": {"context": "/checkout"},
                "environment": {"TZ": "Australia/Melbourne"},
                "volumes": [
                    {
                        "type": "bind",
                        "source": "${CRATE_DIGGER_HOST_" + name + ":?Set host directory}",
                        "target": target,
                        "read_only": target == "/rekordbox",
                        "bind": {"create_host_path": False},
                    }
                    for name, target in (
                        ("CONFIG", "/config"),
                        ("DATA", "/data"),
                        ("MUSIC", "/music"),
                        ("REKORDBOX", "/rekordbox"),
                    )
                ],
            }
        },
        "volumes": {"data": {}},
        "networks": {"caddy_default": {"external": True}},
        "secrets": {"openai_api_key": {"file": "${OPENAI_API_KEY_FILE:?Set file}"}},
    }


class GitHub:
    def __init__(self, parent=None, main=None, unchanged=False, fail_at=None):
        self.parent = parent
        self.main = iter(main or [REVISION, REVISION])
        self.unchanged = unchanged
        self.fail_at = fail_at
        self.calls = []

    def __call__(self, method, path, payload=None):
        self.calls.append((method, path, payload))
        if self.fail_at and self.fail_at in path:
            raise RuntimeError("GitHub request failed")
        if path.endswith("/git/ref/heads/main"):
            return {"object": {"sha": next(self.main)}}
        if "/git/matching-refs/" in path:
            return (
                [{"ref": "refs/heads/deploy", "object": {"sha": self.parent}}]
                if self.parent
                else []
            )
        if path.endswith("/git/commits/" + PARENT):
            return {"tree": {"sha": "tree" if self.unchanged else "previous-tree"}}
        if path.endswith("/git/commits/" + REVISION):
            return {"author": {"name": "Ryan", "email": "owner@example.test"}}
        return {"sha": path.rsplit("/", 1)[-1].removeprefix("git/")}

    def mutations(self, suffix):
        return [c for c in self.calls if c[0] != "GET" and c[1].endswith(suffix)]


class DeploymentTests(unittest.TestCase):
    def test_render_pins_image_and_preserves_runtime_mounts(self):
        original = compose()
        before = copy.deepcopy(original)
        result = deployment(original, IMAGE, REVISION)
        service = result["services"]["crate-digger"]
        self.assertEqual(original, before)
        self.assertEqual(service["image"], IMAGE)
        self.assertEqual(service["pull_policy"], "always")
        self.assertNotIn("build", service)
        self.assertNotIn("name", result)
        self.assertNotIn("volumes", result)
        self.assertEqual(service["volumes"], before["services"]["crate-digger"]["volumes"])
        self.assertEqual(result["secrets"], before["secrets"])
        self.assertEqual(result["networks"], before["networks"])

    def test_render_refuses_mutable_or_foreign_registry_images(self):
        for image in ("ghcr.io/owner/app:latest", "docker.io/owner/app@sha256:" + "a" * 64):
            with self.subTest(image=image), self.assertRaises(ValueError):
                deployment(compose(), image, REVISION)
        with self.assertRaises(ValueError):
            deployment(compose(), IMAGE, "short-sha")

    def test_render_refuses_mounts_that_could_create_empty_data(self):
        config = compose()
        config["services"]["crate-digger"]["volumes"][1]["bind"]["create_host_path"] = True
        with self.assertRaises(ValueError):
            deployment(config, IMAGE, REVISION)

    def test_first_promotion_creates_only_the_deployment_branch(self):
        api = GitHub()
        result = promote(
            deployment(compose(), IMAGE, REVISION), "ryannortham/dj-crate-digger", REVISION, api
        )
        self.assertIn("Promoted", result)
        commit = api.mutations("/git/commits")[0][2]
        self.assertEqual(commit["parents"], [])
        self.assertEqual(commit["author"], commit["committer"])
        ref = api.mutations("/git/refs")[0][2]
        self.assertEqual(ref["ref"], "refs/heads/deploy")
        blob = api.mutations("/git/blobs")[0][2]
        self.assertEqual(json.loads(blob["content"])["services"]["crate-digger"]["image"], IMAGE)

    def test_existing_branch_advances_without_force(self):
        api = GitHub(parent=PARENT)
        promote(
            deployment(compose(), IMAGE, REVISION), "ryannortham/dj-crate-digger", REVISION, api
        )
        self.assertEqual(api.mutations("/git/commits")[0][2]["parents"], [PARENT])
        self.assertIs(api.mutations("/git/refs/heads/deploy")[0][2]["force"], False)

    def test_unchanged_definition_does_not_redeploy(self):
        api = GitHub(parent=PARENT, unchanged=True)

        # The mock GitHub tree identity represents the same published definition.
        def same_tree(method, path, payload=None):
            result = api(method, path, payload)
            return {"sha": "tree"} if path.endswith("/git/trees") else result

        result = promote(
            deployment(compose(), IMAGE, REVISION),
            "ryannortham/dj-crate-digger",
            REVISION,
            same_tree,
        )
        self.assertIn("unchanged", result)
        self.assertFalse(api.mutations("/git/commits"))

    def test_old_build_and_main_race_never_advance_the_branch(self):
        for heads in (["d" * 40], [REVISION, "d" * 40]):
            with self.subTest(heads=heads):
                api = GitHub(main=heads)
                result = promote(
                    deployment(compose(), IMAGE, REVISION),
                    "ryannortham/dj-crate-digger",
                    REVISION,
                    api,
                )
                self.assertIn("Skipped", result)
                self.assertFalse(api.mutations("/git/refs"))
                self.assertFalse(api.mutations("/git/refs/heads/deploy"))

    def test_failed_api_call_preserves_the_current_deployment(self):
        api = GitHub(parent=PARENT, fail_at="/git/trees")
        with self.assertRaises(RuntimeError):
            promote(
                deployment(compose(), IMAGE, REVISION), "ryannortham/dj-crate-digger", REVISION, api
            )
        self.assertFalse(api.mutations("/git/refs/heads/deploy"))

    def test_mismatched_repository_is_rejected_before_any_api_call(self):
        api = GitHub()
        with self.assertRaises(ValueError):
            promote(deployment(compose(), IMAGE, REVISION), "other/project", REVISION, api)
        self.assertFalse(api.calls)


if __name__ == "__main__":
    unittest.main()
