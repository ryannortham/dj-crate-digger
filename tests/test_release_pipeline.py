"""Release payload validation runs without app dependencies or credentials."""

import hashlib
import io
import json
import tempfile
import unittest
import zipfile
from contextlib import redirect_stdout
from pathlib import Path
from runpy import run_path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
publication = run_path(str(ROOT / "scripts/publish_image.py"))
report = run_path(str(ROOT / "scripts/release_timing.py"))["report"]
verify = run_path(str(ROOT / "scripts/verify_installers.py"))["verify"]


class InstallerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        archive = self.directory / "collection-host-macos-arm64.zip"
        with zipfile.ZipFile(archive, "w") as bundle:
            bundle.writestr("collection-host/collection-host", b"test fixture")
        self.checksum(archive)

    def checksum(self, archive):
        archive.with_suffix(".zip.sha256").write_text(
            f"{hashlib.sha256(archive.read_bytes()).hexdigest()}  {archive.name}\n"
        )

    def test_apple_silicon_archive_required(self):
        verify(self.directory)
        (self.directory / "collection-host-macos-arm64.zip").unlink()
        with self.assertRaises(FileNotFoundError):
            verify(self.directory)

    def test_missing_checksum_rejected(self):
        next(self.directory.glob("*.sha256")).unlink()
        with self.assertRaises(FileNotFoundError):
            verify(self.directory)

    def test_modified_archive_rejected(self):
        next(self.directory.glob("*.zip")).write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "Checksum mismatch"):
            verify(self.directory)

    def test_misdirected_checksum_rejected(self):
        checksum = next(self.directory.glob("*.sha256"))
        checksum.write_text(checksum.read_text().replace("  collection", "  ../collection"))
        with self.assertRaisesRegex(ValueError, "Invalid checksum record"):
            verify(self.directory)

    def test_non_zip_with_matching_checksum_rejected(self):
        archive = next(self.directory.glob("*.zip"))
        archive.write_bytes(b"not a zip")
        self.checksum(archive)
        with self.assertRaises(zipfile.BadZipFile):
            verify(self.directory)

    def test_empty_zip_rejected(self):
        archive = next(self.directory.glob("*.zip"))
        with zipfile.ZipFile(archive, "w"):
            pass
        self.checksum(archive)
        with self.assertRaisesRegex(ValueError, "Invalid archive"):
            verify(self.directory)


class ImageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.layout = Path(self.temp.name)
        self.config = "sha256:" + "b" * 64
        self.layers = [{"size": 7, "digest": "sha256:" + letter * 64} for letter in "de"]
        data = json.dumps({"config": {"digest": self.config}, "layers": self.layers}).encode()
        checksum = hashlib.sha256(data).hexdigest()
        self.digest = "sha256:" + checksum
        self.blob = self.layout / "blobs" / "sha256" / checksum
        self.blob.parent.mkdir(parents=True)
        self.blob.write_bytes(data)
        self.index = self.layout / "index.json"
        self.index.write_text(json.dumps({"manifests": [{"digest": self.digest}]}))
        self.oras = Mock(return_value=self.digest)
        self.sha = "f" * 40

    def publish(self, ref="refs/heads/main", digest=None):
        publish = publication["publish"]
        with patch.dict(publish.__globals__, oras=self.oras):
            return publish(self.layout, digest or self.digest, "Owner/App", self.sha, ref)

    def test_load_and_publish_one_identical_manifest(self):
        self.assertEqual(publication["loaded_digest"](self.layout, self.config), self.digest)
        self.assertEqual(self.publish(), f"ghcr.io/owner/app@{self.digest}")
        self.assertEqual(self.oras.call_count, 2)
        self.oras.assert_any_call(
            "cp",
            "--concurrency",
            "8",
            "--from-oci-layout",
            f"{self.layout}@{self.digest}",
            f"ghcr.io/owner/app:{self.sha}",
        )
        self.oras.assert_called_with("resolve", f"ghcr.io/owner/app:{self.sha}")

    def test_prepare_keeps_new_layers_and_the_exact_manifest(self):
        previous = self.layout / "previous.json"
        old, new = [self.blob.parent / layer["digest"][7:] for layer in self.layers]
        for blob in (old, new):
            blob.write_bytes(b"fixture")
        publication["prepare"](self.layout, previous)
        self.assertTrue(old.exists() and new.exists())
        previous.write_text(json.dumps({"layers": self.layers[:1]}))
        publication["prepare"](self.layout, previous)
        self.assertFalse(old.exists())
        self.assertTrue(new.exists())
        self.assertEqual(publication["manifest"](self.layout)[0], self.digest)

    def test_ambiguous_index_and_different_loaded_image_fail_before_smoke(self):
        with self.assertRaisesRegex(ValueError, "configuration"):
            publication["loaded_digest"](self.layout, "sha256:" + "c" * 64)
        self.index.write_text(json.dumps({"manifests": [{"digest": self.digest}] * 2}))
        with self.assertRaises(ValueError):
            publication["loaded_digest"](self.layout, self.config)

    def test_wrong_handoff_and_corrupt_manifest_fail_before_registry_writes(self):
        with self.assertRaisesRegex(ValueError, "smoke-tested"):
            self.publish(digest="sha256:" + "a" * 64)
        self.blob.write_bytes(b"tampered")
        with self.assertRaisesRegex(ValueError, "checksum"):
            self.publish()
        self.oras.assert_not_called()

    def test_registry_mismatch_blocks_tagging(self):
        self.oras.return_value = "sha256:" + "a" * 64
        with self.assertRaisesRegex(ValueError, "commit digest"):
            self.publish("refs/tags/v1.2.3")
        self.assertEqual(self.oras.call_count, 2)

    def test_tag_points_to_the_verified_digest(self):
        self.publish("refs/tags/v1.2.3")
        self.oras.assert_any_call("tag", f"ghcr.io/owner/app@{self.digest}", "v1.2.3")
        self.oras.assert_called_with("resolve", "ghcr.io/owner/app:v1.2.3")
        self.oras.side_effect = ["", self.digest, "", "sha256:" + "a" * 64]
        with self.assertRaisesRegex(ValueError, "version digest"):
            self.publish("refs/tags/v1.2.3")


class TimingTests(unittest.TestCase):
    def setUp(self):
        self.run = {
            "html_url": "https://example.test",
            "head_sha": "a" * 40,
            "run_attempt": 1,
            "created_at": "2026-12-12T01:00:00Z",
            "event": "push",
            "head_branch": "main",
            "conclusion": "success",
        }

        def stage(name, start, end, steps=None):
            return {
                "name": name,
                "started_at": f"2026-12-12T01:{start}Z",
                "completed_at": f"2026-12-12T01:{end}Z",
                "conclusion": "success",
                "steps": steps or [],
            }

        self.jobs = [
            stage("image", "00:20", "03:20"),
            stage("native (arm64)", "00:10", "02:10"),
            stage("publish", "03:30", "04:30"),
            stage(
                "deployment",
                "04:40",
                "05:02",
                [
                    stage("Promote tested image for Portainer polling", "04:50", "05:00"),
                    stage("Record completed promotion", "05:00", "05:01"),
                ],
            ),
        ]

    def test_overlapping_jobs_and_queue_time_count_once(self):
        with redirect_stdout(io.StringIO()) as output:
            self.assertTrue(report(self.run, self.jobs))
        self.assertIn("Through promotion: 300s", output.getvalue())
        self.assertIn("Runner minutes: 6.37", output.getvalue())
        self.assertIn("image: 20s before start", output.getvalue())
        self.assertIn("publish: 10s before start", output.getvalue())

    def test_workflow_display_names_preserve_timing(self):
        self.jobs[0]["name"] = "Application tests / Validate CI results"
        self.jobs[1]["name"] = "Mac / Apple silicon installer"
        self.jobs[2]["name"] = "Publish Docker image"
        self.jobs[3]["name"] = "Update deployment branch"
        promote, record = self.jobs[3]["steps"]
        promote["name"] = "Update deploy branch"
        record["name"] = "Record promoted image"
        workflow = (ROOT / ".github/workflows/ci.yaml").read_text()
        for item in [*self.jobs, promote, record]:
            self.assertIn("name: " + item["name"].split(" / ")[0], workflow)
        with redirect_stdout(io.StringIO()) as output:
            self.assertTrue(report(self.run, self.jobs))
            promote["conclusion"] = "skipped"
            self.assertFalse(report(self.run, self.jobs))
        self.assertIn("Through promotion: 300s", output.getvalue())

    def test_over_budget_cancelled_stale_and_failed_runs_never_qualify(self):
        with redirect_stdout(io.StringIO()):
            self.assertFalse(report(self.run | {"created_at": "2026-12-12T00:59:59Z"}, self.jobs))
            self.assertFalse(report(self.run | {"conclusion": "cancelled"}, self.jobs))
            self.jobs[0]["conclusion"] = "failure"
            self.assertFalse(report(self.run, self.jobs))
            self.jobs[0]["conclusion"] = "success"
            self.jobs[-1]["steps"][-1]["conclusion"] = "skipped"
            self.assertFalse(report(self.run, self.jobs))


if __name__ == "__main__":
    unittest.main()
