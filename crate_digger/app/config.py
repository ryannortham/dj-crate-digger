"""Infrastructure configuration. Taste settings live in the database, not here."""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from shutil import copy2
from typing import TYPE_CHECKING, Any
from uuid import uuid4

import yaml
from pydantic import BaseModel, Field, PrivateAttr, TypeAdapter, field_validator, model_validator

from crate_digger.acquisition.config import AcquisitionConfig
from crate_digger.collection.source import LibraryConfig
from crate_digger.discovery.source import FetchConfig
from crate_digger.integrations import REGISTRY
from crate_digger.plugins import LOCAL, ConfigModel, PluginConfig, SecretRef, secret

if TYPE_CHECKING:
    from crate_digger.db import Database

__all__ = ["LOCAL", "AppConfig", "LibraryConfig", "SecretRef", "load_config"]


class EnrichmentConfig(ConfigModel):
    lookup_budget: int = Field(default=200, ge=0, le=500)


class DatabaseConfig(ConfigModel):
    path: Path = LOCAL / "crate_digger.db"


class CollectionHostsConfig(ConfigModel):
    # Only tagged releases bundle the installer. Other builds hide absent files.
    # Explicit configuration can override these paths, or {} can disable downloads.
    installers: dict[str, Path] = Field(
        default_factory=lambda: {
            "macos-arm64": Path("/opt/crate-digger/installers/collection-host-macos-arm64.zip")
        }
    )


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


def _default_trusted_proxies() -> list[str]:
    raw = os.environ.get("CRATE_DIGGER_TRUSTED_PROXIES", "")
    return [item.strip() for item in raw.split(",") if item.strip()]


class ApiConfig(ConfigModel):
    public_origin: str = "https://localhost"
    development: bool = False
    trusted_proxies: list[str] = Field(
        default_factory=_default_trusted_proxies, validate_default=True
    )

    host: str = "127.0.0.1"
    port: int = 8000
    token: SecretRef = Field(
        default_factory=lambda: secret("CRATE_DIGGER_TOKEN", "crate_digger_token")
    )

    @field_validator("trusted_proxies")
    @classmethod
    def _trusted_addresses(cls, values: list[str]) -> list[str]:
        from ipaddress import ip_network

        for value in values:
            network = ip_network(value, strict=False)
            if network.prefixlen == 0:
                raise ValueError("Trust only the reverse proxy addresses or narrow networks")
        return values


# Shared keys that moved; each plugin declares its own in `moved_keys`.
MOVED_KEYS = {
    "library.preserved_duos": "the database; manage composite names in Settings → Artists",
    "fetch.max_anchor_artists": "fetch.max_search_targets",
    "fetch.anchor_cooldown_productive_hours": "fetch.search_target_cooldown_productive_hours",
    "fetch.anchor_cooldown_empty_hours": "fetch.search_target_cooldown_empty_hours",
    "fetch.anchor_cooldown_error_hours": "fetch.search_target_cooldown_error_hours",
}


class AppConfig(ConfigModel):
    _loaded: bool = PrivateAttr(default=False)
    _legacy_composites: list[str] | None = PrivateAttr(default=None)
    _path: Path = PrivateAttr(
        default_factory=lambda: Path(os.environ.get("CRATE_DIGGER_CONFIG", "config.yaml")).resolve()
    )
    enrichment: EnrichmentConfig = Field(default_factory=EnrichmentConfig)
    library: LibraryConfig = Field(default_factory=LibraryConfig)
    # Collections by plugin name, in precedence order; unlisted ones follow with defaults.
    collections: dict[str, PluginConfig] = Field(default_factory=dict, validate_default=True)
    database: DatabaseConfig = Field(default_factory=DatabaseConfig)
    collection_hosts: CollectionHostsConfig = Field(default_factory=CollectionHostsConfig)
    fetch: FetchConfig = Field(default_factory=FetchConfig)
    # Tracklist sources by plugin name; `tracklists fetch` runs the enabled ones in this order.
    sources: dict[str, PluginConfig] = Field(default_factory=dict, validate_default=True)
    judge: JudgeConfig = Field(default_factory=JudgeConfig)
    # Track providers by plugin name: listening links.
    providers: dict[str, PluginConfig] = Field(default_factory=dict, validate_default=True)
    acquisition: AcquisitionConfig = Field(default_factory=AcquisitionConfig)
    downloaders: dict[str, PluginConfig] = Field(default_factory=dict, validate_default=True)
    importers: dict[str, PluginConfig] = Field(default_factory=dict, validate_default=True)

    @field_validator("downloaders", "importers", mode="before")
    @classmethod
    def _validate_acquisition(cls, value, info):
        return REGISTRY.configs(
            "downloader" if info.field_name == "downloaders" else "importer", value
        )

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
    config_path = (path or Path(os.environ.get("CRATE_DIGGER_CONFIG", "config.yaml"))).expanduser()
    raw = {}
    if config_path.exists():
        raw = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    library = raw.get("library") or {}
    legacy = (
        TypeAdapter(list[str]).validate_python(library.pop("preserved_duos"))
        if "preserved_duos" in library
        else None
    )
    config = AppConfig.model_validate(raw)
    resolve_paths(config, config_path)
    config._legacy_composites = legacy
    return config


def resolve_paths(config: AppConfig, path: Path) -> None:
    """Anchor explicit relative paths to configuration; defaults use the data directory."""
    config._path = path.expanduser().resolve()
    config._loaded = True
    parent = config._path.parent
    data = Path(os.environ.get("CRATE_DIGGER_DATA_DIR", str(parent / LOCAL))).expanduser()
    data_dir = data.resolve() if data.is_absolute() else (parent / data).resolve()

    def resolved(value: Path, explicit: bool) -> Path:
        value = value.expanduser()
        if not explicit:
            for root, destination in (
                (LOCAL, data_dir),
                (Path("/data"), data_dir),
                (Path("/config"), parent),
            ):
                if value.is_relative_to(root):
                    return destination / value.relative_to(root)
        return value if value.is_absolute() else (parent / value).resolve()

    def walk(value: Any, explicit: bool) -> Any:
        if isinstance(value, Path):
            return resolved(value, explicit)
        if isinstance(value, BaseModel):
            for key in type(value).model_fields:
                setattr(
                    value,
                    key,
                    walk(getattr(value, key), explicit and key in value.model_fields_set),
                )
        elif isinstance(value, dict):
            return {key: walk(item, explicit) for key, item in value.items()}
        elif isinstance(value, list):
            return [walk(item, explicit) for item in value]
        return value

    walk(config, True)


def migrate_composites(config: AppConfig, db: Database) -> None:
    """Import the retired config key once, then remove it from the backed-up YAML file."""
    from crate_digger.app.connections import _atomic_write
    from crate_digger.db.names import aliases, change, rules
    from crate_digger.text.normalise import clean_token

    if config._legacy_composites is None:
        return
    path = config._path
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    library = raw.get("library") or {}
    if library.get("preserved_duos") != config._legacy_composites:
        raise ValueError("Configuration changed while importing composite names; reload it")
    backup_dir = db.path.parent / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    suffix = f"before-artists-{uuid4().hex[:8]}"
    copy2(path, backup_dir / f"{path.name}.{suffix}")
    # Commit first: an interrupted or failed file update can be retried without losing names.
    with db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        with (
            sqlite3.connect(db.path) as source,
            sqlite3.connect(backup_dir / f"{db.path.name}.{suffix}") as backup,
        ):
            source.backup(backup)
        keys = {clean_token(r["name"]) for r in rules(conn)} | aliases(conn).keys()
        for name in config._legacy_composites:
            if clean_token(name) not in keys:
                change(conn, db, name, [])
                keys.add(clean_token(name))
    del library["preserved_duos"]
    _atomic_write(path, yaml.safe_dump(raw, sort_keys=False, allow_unicode=True))
    config._legacy_composites = None
