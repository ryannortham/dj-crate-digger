"""Infrastructure configuration. Taste settings live in the database, not here."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import yaml
from pydantic import AnyHttpUrl, Field, field_validator, model_validator

from crate_digger.collection.source import LibraryConfig
from crate_digger.discovery.source import FetchConfig
from crate_digger.integrations import REGISTRY
from crate_digger.plugins import LOCAL, ConfigModel, PluginConfig, SecretRef, secret

__all__ = ["LOCAL", "AppConfig", "LibraryConfig", "SecretRef", "load_config"]


class EnrichmentConfig(ConfigModel):
    lookup_budget: int = Field(default=200, ge=0, le=500)


class DatabaseConfig(ConfigModel):
    path: Path = LOCAL / "crate_digger.db"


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


class ApiConfig(ConfigModel):
    host: str = "127.0.0.1"
    port: int = 8000
    base_url: str = "http://localhost:8000"
    token: SecretRef = Field(
        default_factory=lambda: secret("CRATE_DIGGER_TOKEN", "crate_digger_token")
    )

    @field_validator("base_url")
    @classmethod
    def _base_url(cls, value: str) -> str:
        parsed = urlsplit(value)
        if (
            parsed.scheme not in ("http", "https")
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or "?" in value
            or "#" in value
            or any(character.isspace() for character in value)
            or "\\" in value
        ):
            raise ValueError(
                "base_url must be an HTTP(S) URL without credentials, query or fragment"
            )
        try:
            _ = parsed.port
        except ValueError as error:
            raise ValueError("base_url must have a valid port") from error
        AnyHttpUrl(value)
        return value.rstrip("/")


# Shared keys that moved; each plugin declares its own in `moved_keys`.
MOVED_KEYS = {
    "library.music_path": "library.root",
    "fetch.max_anchor_artists": "fetch.max_search_targets",
    "fetch.anchor_cooldown_productive_hours": "fetch.search_target_cooldown_productive_hours",
    "fetch.anchor_cooldown_empty_hours": "fetch.search_target_cooldown_empty_hours",
    "fetch.anchor_cooldown_error_hours": "fetch.search_target_cooldown_error_hours",
}


class AppConfig(ConfigModel):
    enrichment: EnrichmentConfig = Field(default_factory=EnrichmentConfig)
    library: LibraryConfig = Field(default_factory=LibraryConfig)
    # Collections by plugin name, in precedence order; unlisted ones follow with defaults.
    collections: dict[str, PluginConfig] = Field(default_factory=dict, validate_default=True)
    database: DatabaseConfig = Field(default_factory=DatabaseConfig)
    fetch: FetchConfig = Field(default_factory=FetchConfig)
    # Tracklist sources by plugin name; `tracklists fetch` runs the enabled ones in this order.
    sources: dict[str, PluginConfig] = Field(default_factory=dict, validate_default=True)
    judge: JudgeConfig = Field(default_factory=JudgeConfig)
    # Track providers by plugin name: links, and playlists for those that have them.
    providers: dict[str, PluginConfig] = Field(default_factory=dict, validate_default=True)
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

    @field_validator("sources", mode="before")
    @classmethod
    def _validate_sources(cls, value: Any) -> dict[str, Any]:
        return REGISTRY.configs("source", value)

    @field_validator("providers", mode="before")
    @classmethod
    def _validate_providers(cls, value: Any) -> dict[str, Any]:
        return REGISTRY.configs("provider", value)

    def enabled_providers(self) -> list[str]:
        return [name for name, config in self.providers.items() if config.enabled]

    def enabled_collections(self) -> list[str]:
        return [name for name, config in self.collections.items() if config.enabled]

    def enabled_sources(self) -> list[str]:
        return [name for name, config in self.sources.items() if config.enabled]


def load_config(path: Path | None = None) -> AppConfig:
    """Load config from the given path, CRATE_DIGGER_CONFIG or ./config.yaml."""
    config_path = path or Path(os.environ.get("CRATE_DIGGER_CONFIG", "config.yaml"))
    raw = {}
    if config_path.exists():
        raw = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    return AppConfig.model_validate(raw)
