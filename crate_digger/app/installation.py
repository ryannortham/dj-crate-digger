"""First-start storage preparation and protection against a missing established data volume."""

from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import TYPE_CHECKING
from uuid import uuid4

import yaml

if TYPE_CHECKING:
    from crate_digger.app.config import AppConfig


def _markers(config: AppConfig) -> tuple[Path, Path]:
    return (
        config._path.with_name(config._path.name + ".installation.json"),
        config.database.path.with_name(config.database.path.name + ".installation-id"),
    )


def check_storage(config: AppConfig) -> None:
    """Read-only guard, including for CLI callers that could otherwise create an empty database."""
    if not config._loaded:
        return
    marker, identity = _markers(config)
    if not marker.exists():
        return
    try:
        saved = json.loads(marker.read_text())
        valid = (
            config.database.path.is_file()
            and isinstance(saved["id"], str)
            and len(saved["id"]) == 32
            and identity.read_text().strip() == saved["id"]
            and saved["version"] == 1
        )
        if valid:
            with sqlite3.connect(config.database.path.as_uri() + "?mode=ro", uri=True) as conn:
                valid = conn.execute("PRAGMA user_version").fetchone()[0] > 0 and (
                    conn.execute(
                        "SELECT count(*) FROM sqlite_master WHERE type='table' "
                        "AND name IN ('tracks','settings')"
                    ).fetchone()[0]
                    == 2
                )
    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error):
        valid = False
    if not valid:
        raise ValueError(
            "The saved installation's data is missing or does not match its configuration. "
            "Restore the data directory or volume before starting; a new database was not created."
        )


def _create(path: Path, content: str) -> None:
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as file:
            temporary = Path(file.name)
            file.write(content)
            file.flush()
            os.fsync(file.fileno())
        os.link(temporary, path)
    except FileExistsError:
        pass
    finally:
        if temporary:
            temporary.unlink(missing_ok=True)


def prepare(path: Path | None = None) -> AppConfig:
    """Initialise only missing configuration; never contact providers or assess tracks."""
    from crate_digger.app.config import load_config

    config = load_config(path)
    try:
        if not config._path.exists():
            if _markers(config)[1].exists():
                raise ValueError(
                    "Saved application data exists but its configuration is missing. "
                    "Restore the configuration directory or volume before starting."
                )
            template = os.environ.get("CRATE_DIGGER_CONFIG_TEMPLATE")
            raw = yaml.safe_load(Path(template).expanduser().read_text()) if template else {}
            config._path.parent.mkdir(parents=True, exist_ok=True)
            _create(config._path, yaml.safe_dump(raw or {}, sort_keys=False))
            config = load_config(path)
        check_storage(config)
        for directory in {config._path.parent, config.database.path.parent}:
            directory.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(prefix=".crate-digger-startup-", dir=directory) as probe:
                probe.write(b"check")
                probe.flush()
                os.fsync(probe.fileno())
        # Once migrated, legacy environment/mount values no longer own the instance key.
        from crate_digger.app.auth import InstanceKey

        if not InstanceKey.migrated(config.database.path):
            token = config.api.token
            if not token.read() and (
                any(file.is_file() for file in token.files)
                or (token.files and token.files[-1].is_relative_to(Path("/run/secrets")))
            ):
                raise ValueError(
                    "The configured API token is empty or missing. "
                    "Restore its secret file before starting; it was not replaced."
                )
    except OSError:
        raise ValueError(
            "Application storage is not accessible. Check the configuration, data and secret "
            "mounts and their permissions for the container user."
        ) from None
    return config


def record(config: AppConfig) -> None:
    """Record successful initialisation after the database has been created or adopted."""
    from crate_digger.app.connections import _atomic_write

    marker, identity = _markers(config)
    if marker.exists():
        check_storage(config)
        return
    _create(identity, uuid4().hex + "\n")
    _atomic_write(marker, json.dumps({"version": 1, "id": identity.read_text().strip()}))
