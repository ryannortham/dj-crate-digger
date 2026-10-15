"""Infrastructure configuration. Taste settings live in the database, not here."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import Field, field_validator, model_validator

from crate_digger.collection.source import LibraryConfig
from crate_digger.integrations import REGISTRY
from crate_digger.plugins import LOCAL, ConfigModel, PluginConfig, SecretRef, secret

__all__ = ["LOCAL", "AppConfig", "LibraryConfig", "SecretRef", "load_config"]


class DatabaseConfig(ConfigModel):
    path: Path = LOCAL / "crate_digger.db"


class Tracklists1001Config(ConfigModel):
    max_anchor_artists: int = 10
    max_tracklists_per_search: int = 2
    max_tracks_per_tracklist: int | None = None
    max_tracklist_age_days: int = 92
    skip_undated_tracklists: bool = False
    skip_known_tracklists: bool = True
    anchor_cooldown_productive_hours: int = 168
    anchor_cooldown_empty_hours: int = 336
    anchor_cooldown_error_hours: int = 24
    blocked_backoff_hours: int = 24
    delay_between_artists_seconds: float = 6.0
    delay_between_tracklists_seconds: float = 3.0
    page_timeout_seconds: float = 45.0
    # Manual CAPTCHA solving in a headed browser; set by --headed, never by the API.
    pause_for_captcha: bool = False
    captcha_wait_timeout_seconds: float = 300.0
    user_data_dir: Path | None = LOCAL / "browser" / "1001tracklists"
    save_debug_artifacts: bool = True
    debug_dir: Path = LOCAL / "debug" / "1001tracklists"
    user_agent: str = (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0 Safari/537.36"
    )


class PlaywrightConfig(ConfigModel):
    browser: Literal["chromium", "firefox", "webkit"] = "chromium"
    headless: bool = True
    slow_mo_ms: int = 0


def _default_backend() -> str:
    return REGISTRY.of_kind("judge")[0].name


class JudgeConfig(ConfigModel):
    """The active backend's name (default: the first registered), then a section per backend."""

    backend: str = Field(default_factory=_default_backend)
    backends: dict[str, ConfigModel] = Field(default_factory=dict, validate_default=True)

    @model_validator(mode="before")
    @classmethod
    def _sections(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        data = dict(data)
        backend = data.pop("backend", None) or _default_backend()
        backends = data.pop("backends", None) or data
        return {"backend": backend, "backends": backends}

    @field_validator("backends", mode="before")
    @classmethod
    def _validate_backends(cls, value: Any) -> dict[str, ConfigModel]:
        return REGISTRY.configs("judge", value)

    @model_validator(mode="after")
    def _known_backend(self) -> JudgeConfig:
        REGISTRY.get("judge", self.backend)
        return self

    @property
    def active(self) -> ConfigModel:
        return self.backends[self.backend]


class TidalConfig(ConfigModel):
    playlist_name: str = "Crate Digger Review"
    playlist_max_tracks: int = 50
    session_path: Path = LOCAL / "tidal-session.json"
    match_threshold: int = 85
    search_cooldown_days: int = 7


class ApiConfig(ConfigModel):
    host: str = "127.0.0.1"
    port: int = 8000
    token: SecretRef = Field(
        default_factory=lambda: secret("CRATE_DIGGER_TOKEN", "crate_digger_token")
    )


# Shared keys that moved; each plugin declares its own in `moved_keys`.
MOVED_KEYS = {"library.music_path": "library.root"}


class AppConfig(ConfigModel):
    library: LibraryConfig = Field(default_factory=LibraryConfig)
    # Collections by plugin name, in precedence order; unlisted ones follow with defaults.
    collections: dict[str, PluginConfig] = Field(default_factory=dict, validate_default=True)
    database: DatabaseConfig = Field(default_factory=DatabaseConfig)
    tracklists_1001: Tracklists1001Config = Field(default_factory=Tracklists1001Config)
    playwright: PlaywrightConfig = Field(default_factory=PlaywrightConfig)
    judge: JudgeConfig = Field(default_factory=JudgeConfig)
    tidal: TidalConfig = Field(default_factory=TidalConfig)
    api: ApiConfig = Field(default_factory=ApiConfig)

    @model_validator(mode="before")
    @classmethod
    def _moved(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        for old, new in (MOVED_KEYS | REGISTRY.moved_keys()).items():
            section, _, key = old.partition(".")
            value = data.get(section)
            if (key and isinstance(value, dict) and key in value) or (not key and section in data):
                raise ValueError(f"config key `{old}` has moved to {new}")
        return data

    @field_validator("collections", mode="before")
    @classmethod
    def _validate_collections(cls, value: Any) -> dict[str, Any]:
        return REGISTRY.configs("collection", value)

    def enabled_collections(self) -> list[str]:
        return [name for name, config in self.collections.items() if config.enabled]


def load_config(path: Path | None = None) -> AppConfig:
    """Load config from the given path, CRATE_DIGGER_CONFIG or ./config.yaml."""
    config_path = path or Path(os.environ.get("CRATE_DIGGER_CONFIG", "config.yaml"))
    raw = {}
    if config_path.exists():
        raw = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    return AppConfig.model_validate(raw)
