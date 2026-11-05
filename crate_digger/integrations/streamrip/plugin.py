"""Streamrip runtime configuration, with no network calls on reads."""

import json
import os
import subprocess
from pathlib import Path

from pydantic import Field

from crate_digger.acquisition.protocols import Downloader
from crate_digger.plugins import PluginConfig


class StreamripConfig(PluginConfig):
    enabled: bool = False
    python: Path = Path("/opt/acquisition/bin/python")
    # Accepted for existing installations; downloads no longer read separate credentials.
    config_path: Path | None = None
    quality: int = Field(
        default=1,
        ge=0,
        le=3,
        json_schema_extra={
            "options": [
                [0, "256kbps AAC"],
                [1, "320kbps AAC"],
                [2, "16/44.1 FLAC"],
                [3, "24/44.1 FLAC"],
            ]
        },
    )


class Streamrip(Downloader):
    name = "streamrip"
    label = "Streamrip"
    providers = ("tidal",)
    config_model = StreamripConfig
    uses_provider_session = True
    setup_description = "Download saved matches using your existing Tidal connection."
    setup_fields = {
        "quality": (
            "Streamrip quality",
            "Available quality depends on the track and your Tidal plan.",
        ),
    }

    def health(self):
        hints = []
        if not self.config.python.is_file():
            hints.append("Install the bundled acquisition runtime.")
        return hints

    def check(self):
        if hints := self.health():
            raise ValueError(" ".join(hints))
        return "Download runtime is present. Downloads use your existing Tidal connection."

    def check_session(self, session):
        self.check()
        try:
            result = subprocess.run(  # noqa: S603 - Fixed runtime and bridge; credentials use private stdin.
                [str(part) for part in self.command()],
                input=json.dumps(
                    {"mode": "check", "quality": self.config.quality, "session": session}
                ),
                text=True,
                capture_output=True,
                timeout=30,
                env={
                    key: value
                    for key, value in os.environ.items()
                    if key in ("PATH", "HOME", "LANG", "SSL_CERT_FILE", "SSL_CERT_DIR")
                },
            )
            receipt = json.loads(result.stdout)
        except (OSError, subprocess.SubprocessError, ValueError):
            raise ValueError(
                "Streamrip could not complete its connection test. Check the download runtime and retry."
            ) from None
        if result.returncode or receipt != {"result": {"checked": True}}:
            raise ValueError(
                "Streamrip could not verify Tidal access. Check the Tidal connection and retry."
            )
        return "Streamrip can use your connected Tidal account."

    def request_options(self):
        return {"quality": self.config.quality}

    def command(self):
        return [self.config.python, Path(__file__).with_name("bridge.py")]

    def request(self, job, root, staging):
        return {
            "root": str(root),
            "quality": job["detail"]["request_options"]["quality"],
            "external_id": job["external_id"],
        }
