"""Local acquisition infrastructure; credentials belong to the downloader config."""

from pathlib import Path

from pydantic import Field

from crate_digger.plugins import ConfigModel


class AcquisitionConfig(ConfigModel):
    enabled: bool = False
    staging: Path = Path("/data/downloads")
    slots: int = Field(default=2, ge=1, le=4)
    timeout_seconds: int = Field(default=1800, ge=30, le=7200)
    # Confirm this app owns imports to its music destination.
    exclusive_imports: bool = False
