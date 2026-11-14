"""Verify the two native archives before building or publishing a release."""

import hashlib
import sys
import zipfile
from pathlib import Path

ARCHITECTURES = ("arm64", "x86_64")


def verify(directory: Path) -> None:
    for architecture in ARCHITECTURES:
        archive = directory / f"collection-host-macos-{architecture}.zip"
        checksum = archive.with_suffix(".zip.sha256").read_text().split()
        if len(checksum) != 2 or checksum[1].lstrip("*") != archive.name:
            raise ValueError(f"Invalid checksum record: {archive.name}")
        if hashlib.sha256(archive.read_bytes()).hexdigest() != checksum[0]:
            raise ValueError(f"Checksum mismatch: {archive.name}")
        with zipfile.ZipFile(archive) as bundle:
            if not bundle.namelist() or bundle.testzip() is not None:
                raise ValueError(f"Invalid archive: {archive.name}")
        print(f"Verified {archive.name}")


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
