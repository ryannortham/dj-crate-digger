"""Curated connection settings, validated file updates and write-only credentials."""

from __future__ import annotations

import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

import yaml
from pydantic import BaseModel, ValidationError

from crate_digger.app.config import AppConfig, resolve_paths
from crate_digger.plugins import Plugin, SecretRef


class BusyError(RuntimeError):
    """Another operation owns the current configuration."""


def _section(config: AppConfig, kind: str, name: str) -> BaseModel:
    if kind == "judge":
        return config.judge.backends[name]
    return getattr(
        config,
        {
            "collection": "collections",
            "source": "sources",
            "provider": "providers",
            "downloader": "downloaders",
            "importer": "importers",
        }[kind],
    )[name]


def _field(config: AppConfig, kind: str, name: str, key: str) -> tuple[BaseModel, str]:
    if kind == "downloader" and key == "acquisition.enabled":
        return config.acquisition, "enabled"
    model = _section(config, kind, name)
    parts = key.split(".")
    for part in parts[:-1]:
        model = getattr(model, part)
    return model, parts[-1]


def _secret_owner(ref: SecretRef) -> str | None:
    if os.environ.get(ref.env, "").strip():
        return f"Managed by the {ref.env} environment variable. Change it on the server."
    for path in ref.files:
        if path.is_relative_to(Path("/run/secrets")) and (path.is_file() or path == ref.files[-1]):
            return "Provided by deployment. Change this secret in the deployment settings."
        if path.is_file():
            if path != ref.files[-1]:
                return f"Managed by the server secret at {path}. Change it on the server."
            break
    if not ref.files:
        return "Add a secret file in the server configuration first."
    return None


def fields(config: AppConfig, kind: str, name: str, plugin: type[Plugin]) -> list[dict]:
    """Describe editable fields without returning any secret values."""
    definitions = dict(plugin.setup_fields)
    if kind not in ("judge", "downloader", "importer"):
        definitions = {"enabled": ("Use this connection", ""), **definitions}
    if kind == "downloader":
        definitions["acquisition.enabled"] = ("Enable downloads", "")
    result = []
    for key, (label, help_text) in definitions.items():
        model, attribute = _field(config, kind, name, key)
        value = getattr(model, attribute)
        schema = type(model).model_json_schema()["properties"][attribute]
        if isinstance(value, SecretRef):
            owner = _secret_owner(value)
            result.append(
                {
                    "key": key,
                    "label": label,
                    "help": owner or help_text,
                    "type": "password",
                    "value": "",
                    "configured": bool(value.read()),
                    "readonly": bool(owner),
                }
            )
            continue
        choices = schema.get("enum", [])
        options = schema.get("options")
        field_type = "choice" if options else "select" if choices else schema.get("type", "text")
        result.append(
            {
                "key": key,
                "label": label,
                "help": help_text,
                "type": field_type,
                "choices": choices,
                **({"options": options} if options else {}),
                "value": model.model_dump(mode="json")[attribute],
                **({"directory": True} if schema.get("format") == "directory" else {}),
                **{key: schema[key] for key in ("minimum", "maximum") if key in schema},
            }
        )
    return result


def _atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
            temporary = Path(file.name)
            file.write(content)
            file.flush()
            os.fsync(file.fileno())
        temporary.replace(path)
    finally:
        if temporary:
            temporary.unlink(missing_ok=True)


def _enable_download_connections(raw: dict, config: AppConfig, downloader: str) -> None:
    for section in ("downloaders", "importers"):
        configured = getattr(config, section)
        enabled = [name for name, settings in configured.items() if settings.enabled]
        if len(enabled) > 1:
            raise ValueError(f"Configure exactly one {section[:-1]} before enabling downloads.")
        if enabled:
            continue
        name = downloader if section == "downloaders" else next(iter(configured), None)
        if not name or (section == "importers" and len(configured) != 1):
            raise ValueError("Configure exactly one importer before enabling downloads.")
        raw[section] = raw.get(section) or {}
        raw[section][name] = (raw[section].get(name) or {}) | {"enabled": True}


def is_path_field(config: AppConfig, kind: str, name: str, key: str) -> bool:
    """Return True if an editable connection setting is a filesystem Path."""
    from crate_digger.integrations import REGISTRY

    plugin = REGISTRY.get(kind, name)
    editable = {item["key"]: item for item in fields(config, kind, name, plugin)}
    if key not in editable:
        return False
    model, attribute = _field(config, kind, name, key)
    return isinstance(getattr(model, attribute), Path)


def configure(config: AppConfig, kind: str, name: str, key: str, value: Any) -> AppConfig:
    """Save one allowlisted field, preserving unrelated configuration and secret references."""
    from crate_digger.integrations import REGISTRY

    plugin = REGISTRY.get(kind, name)
    editable = {field["key"]: field for field in fields(config, kind, name, plugin)}
    if key not in editable:
        raise ValueError(f"{key!r} is not an editable connection setting")
    model, attribute = _field(config, kind, name, key)
    current = getattr(model, attribute)
    if isinstance(current, SecretRef):
        owner = _secret_owner(current)
        if owner:
            raise ValueError(owner)
        if not isinstance(value, str) or not value.strip() or "\n" in value.strip():
            raise ValueError("Enter a non-empty credential on a single line")
        try:
            _atomic_write(current.files[-1], value.strip() + "\n")
        except OSError:
            raise ValueError(
                "Could not save the secret. Check the server's file permissions."
            ) from None
        return config

    if isinstance(value, str) and not value.strip():
        raise ValueError(f"{editable[key]['label']} cannot be blank")
    if isinstance(current, Path) and isinstance(value, str):
        value = str(Path(value).expanduser())

    path = config._path
    try:
        raw = (
            yaml.safe_load(path.read_text(encoding="utf-8"))
            if path.exists()
            else config.model_dump(mode="json", serialize_as_any=True)
        )
        raw = raw or {}
        AppConfig.model_validate(raw)
        prefix = {
            "collection": ["collections", name],
            "source": ["sources", name],
            "provider": ["providers", name],
            "downloader": ["downloaders", name],
            "importer": ["importers", name],
            "judge": ["judge", name],
        }[kind]
        if kind == "judge" and "backends" in raw.get("judge", {}):
            prefix = ["judge", "backends", name]
        parts = (
            key.split(".")
            if kind == "downloader" and key == "acquisition.enabled"
            else prefix + key.split(".")
        )
        section = raw
        for part in parts[:-1]:
            if section.get(part) is None:
                section[part] = {}
            section = section[part]
        section[parts[-1]] = value
        updated = AppConfig.model_validate(raw)
        if kind == "downloader" and key == "acquisition.enabled" and updated.acquisition.enabled:
            _enable_download_connections(raw, updated, name)
            updated = AppConfig.model_validate(raw)
        _atomic_write(path, yaml.safe_dump(raw, sort_keys=False, allow_unicode=True))
    except ValidationError as error:
        messages = "; ".join(item["msg"] for item in error.errors(include_input=False))
        raise ValueError(f"Invalid setting: {messages}") from None
    except (OSError, yaml.YAMLError):
        raise ValueError(
            "Could not save configuration. Check the server's config file and permissions."
        ) from None
    resolve_paths(updated, path)
    return updated


def folders(config: AppConfig, kind: str, name: str, field: str, path: str | None) -> dict:
    """List directories for an exposed folder setting without reading file contents or writing."""
    from crate_digger.integrations import REGISTRY

    plugin = REGISTRY.get(kind, name)
    editable = {item["key"]: item for item in fields(config, kind, name, plugin)}
    if not editable.get(field, {}).get("directory"):
        raise ValueError("This setting does not support folder browsing")
    folder = Path(path if path is not None else editable[field]["value"]).expanduser()
    try:
        folder = folder.resolve()
        if path is None:
            while not folder.is_dir() and folder.parent != folder:
                folder = folder.parent
        children = sorted(
            (
                child
                for child in folder.iterdir()
                if not child.name.startswith(".") and child.is_dir()
            ),
            key=lambda child: (child.name.casefold(), child.name),
        )
    except PermissionError:
        raise ValueError("Permission denied. Choose a folder the server can read.") from None
    except (FileNotFoundError, NotADirectoryError):
        raise ValueError("Folder not found. Choose another location.") from None
    except OSError:
        raise ValueError("Could not read this folder. Check its path and permissions.") from None
    return {
        "path": str(folder),
        "parent": str(folder.parent) if folder.parent != folder else None,
        "breadcrumbs": [
            {"name": parent.name or str(parent), "path": str(parent)}
            for parent in [*reversed(folder.parents), folder]
        ],
        "directories": [{"name": child.name, "path": str(child)} for child in children],
    }
