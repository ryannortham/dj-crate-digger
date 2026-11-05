"""Plugin base, registry and the config primitives every plugin config builds on.

A plugin is one integration of one kind (a collection, a judge backend, a tracklist source or a
track provider, downloader or importer). Each declares a name, a label, its own config model and its capabilities, and
reports setup hints through health(). The registry in `integrations/__init__.py` lists them.
"""

from __future__ import annotations

import os
import secrets
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar, Literal, overload

from pydantic import BaseModel, ConfigDict, Field

if TYPE_CHECKING:
    from crate_digger.collection.source import CollectionSource
    from crate_digger.discovery.source import TracklistSource
    from crate_digger.judging.backend import JudgeBackend
    from crate_digger.providers.provider import Provider

LOCAL = Path("./.local")

Kind = Literal["collection", "judge", "source", "provider", "downloader", "importer"]


class ConfigModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SecretRef(ConfigModel):
    """A secret from an environment variable or, when that is unset, the first existing file."""

    env: str
    files: list[Path] = Field(default_factory=list)

    def read(self) -> str:
        value = os.environ.get(self.env, "").strip()
        if value:
            return value
        for path in self.files:
            if path.is_file():
                return path.read_text(encoding="utf-8").strip()
        return ""

    def sources(self) -> str:
        return " or ".join([self.env, *(str(path) for path in self.files)])

    def ensure(self) -> str:
        """Read the secret, generating a random one in the last file when none is set."""
        value = self.read()
        if value or not self.files:
            return value
        path = self.files[-1]
        path.parent.mkdir(parents=True, exist_ok=True)
        value = secrets.token_urlsafe(24)
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as file:
            file.write(value + "\n")
        return value


def secret(env: str, name: str) -> SecretRef:
    """Environment, then a container secret, then a git-ignored local file."""
    return SecretRef(env=env, files=[Path("/run/secrets") / name, LOCAL / "secrets" / name])


class PluginConfig(ConfigModel):
    """Settings of a plugin that can run alongside others of its kind."""

    enabled: bool = True


class Plugin:
    """Base for every integration. Subclasses set the class attributes below."""

    kind: ClassVar[Kind]
    name: ClassVar[str]
    label: ClassVar[str]
    capabilities: ClassVar[tuple[str, ...]] = ()
    config_model: ClassVar[type[ConfigModel]] = PluginConfig
    # Old config keys this plugin's settings came from, with where they live now.
    moved_keys: ClassVar[dict[str, str]] = {}
    setup_description: ClassVar[str] = ""
    check_description: ClassVar[str] = "Test access using the saved settings."
    # Curated editable fields: local config path -> (label, help).
    setup_fields: ClassVar[dict[str, tuple[str, str]]] = {}
    login_label: ClassVar[str] = ""
    login_browser: ClassVar[bool] = False

    def connection_status(self) -> dict:
        """Cache-only connection and capability evidence, when supplied by a plugin."""
        return {}

    def __init__(self, config: Any):
        self.config = config

    def health(self) -> list[str]:
        """Setup hints for `status` and `integrations list`; empty when ready."""
        return []

    def check(self) -> str:
        """Test real access explicitly; return what was verified or raise on failure."""
        raise NotImplementedError(f"{self.label} does not provide a connection test")

    def login(self, notify: Callable[[str], None]) -> dict:
        """Interactive login; notify() shows steps. Use app.login_control checkpoints/waits
        and guard session persistence with its commit() so owner cancellation is honoured.
        """
        raise NotImplementedError(f"{self.label} has no login")


class Registry:
    """Plugin classes by (kind, name), in registration order."""

    def __init__(self, plugins: Iterable[type[Plugin]] = ()):
        self.plugins: dict[tuple[str, str], type[Plugin]] = {}
        for plugin in plugins:
            self.register(plugin)

    def register(self, plugin: type[Plugin]) -> None:
        key = (plugin.kind, plugin.name)
        if key in self.plugins:
            raise ValueError(f"{plugin.kind} plugin {plugin.name!r} is already registered")
        self.plugins[key] = plugin

    @overload
    def of_kind(self, kind: Literal["collection"]) -> list[type[CollectionSource]]: ...

    @overload
    def of_kind(self, kind: Literal["source"]) -> list[type[TracklistSource]]: ...

    @overload
    def of_kind(self, kind: Literal["judge"]) -> list[type[JudgeBackend]]: ...

    @overload
    def of_kind(self, kind: Literal["provider"]) -> list[type[Provider]]: ...

    @overload
    def of_kind(self, kind: str) -> list[type[Plugin]]: ...

    def of_kind(self, kind: str) -> list:
        return [plugin for (k, _), plugin in self.plugins.items() if k == kind]

    @overload
    def get(self, kind: Literal["collection"], name: str) -> type[CollectionSource]: ...

    @overload
    def get(self, kind: Literal["source"], name: str) -> type[TracklistSource]: ...

    @overload
    def get(self, kind: Literal["judge"], name: str) -> type[JudgeBackend]: ...

    @overload
    def get(self, kind: Literal["provider"], name: str) -> type[Provider]: ...

    @overload
    def get(self, kind: str, name: str) -> type[Plugin]: ...

    def get(self, kind: str, name: str) -> type[Plugin]:
        plugin = self.plugins.get((kind, name))
        if plugin is None:
            names = ", ".join(p.name for p in self.of_kind(kind)) or "none"
            raise ValueError(f"Unknown {kind} {name!r}; registered: {names}")
        return plugin

    def moved_keys(self) -> dict[str, str]:
        return {
            old: new for plugin in self.plugins.values() for old, new in plugin.moved_keys.items()
        }

    def configs(self, kind: str, raw: dict[str, Any] | None) -> dict[str, ConfigModel]:
        """Validate each plugin's section, in config order, then defaults for the rest."""
        raw = dict(raw or {})
        configs: dict[str, ConfigModel] = {}
        for name, section in raw.items():
            plugin = self.get(kind, name)
            if isinstance(section, plugin.config_model):
                configs[name] = section
            else:
                configs[name] = plugin.config_model.model_validate(section or {})
        for plugin in self.of_kind(kind):
            configs.setdefault(plugin.name, plugin.config_model())
        return configs
