"""Curated connection settings, validated file updates and write-only credentials."""

from __future__ import annotations

import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

import yaml
from pydantic import BaseModel, ValidationError

from crate_digger.app.config import AppConfig
from crate_digger.plugins import Plugin, SecretRef


class BusyError(RuntimeError):
    """Another operation owns the current configuration."""


def _section(config: AppConfig, kind: str, name: str) -> BaseModel:
    if kind == "judge":
        return config.judge.backends[name]
    return getattr(
        config, {"collection": "collections", "source": "sources", "provider": "providers"}[kind]
    )[name]


def _field(config: AppConfig, kind: str, name: str, key: str) -> tuple[BaseModel, str]:
    model = _section(config, kind, name)
    parts = key.split(".")
    for part in parts[:-1]:
        model = getattr(model, part)
    return model, parts[-1]


def _secret_owner(ref: SecretRef) -> str | None:
    if os.environ.get(ref.env, "").strip():
        return f"Managed by the {ref.env} environment variable. Change it on the server."
    for path in ref.files:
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
    if kind != "judge":
        definitions = {"enabled": ("Use this connection", ""), **definitions}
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
        field_type = "select" if choices else schema.get("type", "text")
        result.append(
            {
                "key": key,
                "label": label,
                "help": help_text,
                "type": field_type,
                "choices": choices,
                "value": model.model_dump(mode="json")[attribute],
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
            else config.model_dump(mode="json")
        )
        raw = raw or {}
        AppConfig.model_validate(raw)
        prefix = {
            "collection": ["collections", name],
            "source": ["sources", name],
            "provider": ["providers", name],
            "judge": ["judge", name],
        }[kind]
        if kind == "judge" and "backends" in raw.get("judge", {}):
            prefix = ["judge", "backends", name]
        parts = prefix + key.split(".")
        section = raw
        for part in parts[:-1]:
            if section.get(part) is None:
                section[part] = {}
            section = section[part]
        section[parts[-1]] = value
        updated = AppConfig.model_validate(raw)
        _atomic_write(path, yaml.safe_dump(raw, sort_keys=False, allow_unicode=True))
    except ValidationError as error:
        messages = "; ".join(item["msg"] for item in error.errors(include_input=False))
        raise ValueError(f"Invalid setting: {messages}") from None
    except (OSError, yaml.YAMLError):
        raise ValueError(
            "Could not save configuration. Check the server's config file and permissions."
        ) from None
    updated._path = path
    return updated
