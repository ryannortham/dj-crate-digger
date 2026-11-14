"""Release payload validation runs without app dependencies or credentials."""

import hashlib
import tempfile
import unittest
import zipfile
from pathlib import Path
from runpy import run_path

ROOT = Path(__file__).resolve().parents[1]
verify = run_path(str(ROOT / "scripts/verify_installers.py"))["verify"]


class InstallerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        for architecture in ("arm64", "x86_64"):
            archive = self.directory / f"collection-host-macos-{architecture}.zip"
            with zipfile.ZipFile(archive, "w") as bundle:
                bundle.writestr("collection-host/collection-host", b"test fixture")
            self.checksum(archive)

    def checksum(self, archive):
        archive.with_suffix(".zip.sha256").write_text(
            f"{hashlib.sha256(archive.read_bytes()).hexdigest()}  {archive.name}\n"
        )

    def test_both_architectures_required(self):
        verify(self.directory)
        (self.directory / "collection-host-macos-x86_64.zip").unlink()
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


if __name__ == "__main__":
    unittest.main()
