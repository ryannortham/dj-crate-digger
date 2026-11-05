"""Beets settings for the app-owned importer."""

import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from pydantic import Field

from crate_digger.acquisition.protocols import Importer
from crate_digger.plugins import PluginConfig


class BeetsConfig(PluginConfig):
    enabled: bool = False
    python: Path = Path("/opt/acquisition/bin/python")
    config_path: Path = Path("/config/acquisition/beets.yaml")
    database: Path = Path("/data/beets/beets.db")
    library: Path = Field(default=Path("/music"), json_schema_extra={"format": "directory"})


class Beets(Importer):
    name = "beets"
    label = "Beets"
    config_model = BeetsConfig
    setup_description = "Import verified audio and write Crate Digger's authoritative genre."
    setup_fields = {
        "library": (
            "Download location",
            "Where completed downloads are saved after tagging.",
        ),
    }

    def health(self):
        hints = []
        if not self.config.python.is_file():
            hints.append("Install the bundled acquisition runtime.")
        if not self.config.library.is_dir():
            hints.append("Choose an existing folder for downloaded tracks.")
        return hints

    def check(self):
        if hints := self.health():
            raise ValueError(" ".join(hints))
        try:
            with NamedTemporaryFile(
                prefix=".crate-digger-check-", dir=self.config.library
            ) as probe:
                probe.write(b"check")
                probe.flush()
                os.fsync(probe.fileno())
                probe.seek(0)
                if probe.read() != b"check":
                    raise OSError("Read-back failed")
        except OSError:
            raise ValueError(
                "Download location is not writable. Check folder permissions and retry."
            ) from None
        return "Download location supports creating, reading and removing files."

    def command(self):
        return [self.config.python, Path(__file__).with_name("bridge.py")]

    def request(self, job, source, journal, genre):
        return {
            "source": source,
            "journal": str(journal),
            "job_id": job["id"],
            "external_id": job["external_id"],
            "config": str(self.config.config_path),
            "database": str(self.config.database),
            "library": str(self.config.library),
            "genre": genre,
        }
