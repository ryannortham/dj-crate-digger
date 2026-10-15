"""Infrastructure configuration. Taste settings live in the database, not here."""

from __future__ import annotations

import os
import secrets
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

from crate_digger.text.normalise import set_preserved_duos

LOCAL = Path("./.local")


class ConfigModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LibraryConfig(ConfigModel):
    music_path: Path = Field(default_factory=lambda: Path.home() / "Music" / "Collection")
    extensions: list[str] = Field(default_factory=lambda: [".m4a", ".mp4", ".flac", ".mp3"])
    ignored_artists: list[str] = Field(default_factory=lambda: ["Loopmasters", "rekordbox"])
    ignored_genres: list[str] = Field(default_factory=lambda: ["Loop Samples"])
    preserved_duos: list[str] = Field(default_factory=list)
    # Rewrites path prefixes recorded on another machine, e.g. {"/Users/me/Music": "/music"}.
    path_map: dict[str, str] = Field(default_factory=dict)

    def map_path(self, path: str | None) -> str | None:
        if not path:
            return path
        for source, target in sorted(self.path_map.items(), key=lambda item: -len(item[0])):
            if path.startswith(source):
                return target + path[len(source) :]
        return path


class RekordboxConfig(ConfigModel):
    source: Literal["auto", "master_db", "xml"] = "auto"
    db_dir: Path = Field(default_factory=lambda: Path.home() / "Library" / "Pioneer" / "rekordbox")
    xml_path: Path = Field(
        default_factory=lambda: Path.home() / "Music" / "rekordbox" / "export.xml"
    )
    copy_dir: Path = LOCAL / "rekordbox"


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


class DecisionsConfig(ConfigModel):
    base_url: str = "https://api.openai.com/v1"
    model: str = "gpt-6-luna"
    api_key: SecretRef = Field(default_factory=lambda: secret("OPENAI_API_KEY", "openai_api_key"))
    timeout_seconds: float = 60.0
    max_concurrency: int = Field(default=16, ge=1, le=64)
    max_retries: int = Field(default=4, ge=0, le=10)
    usd_per_million_input_tokens: float = 0.10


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


class AppConfig(ConfigModel):
    library: LibraryConfig = Field(default_factory=LibraryConfig)
    rekordbox: RekordboxConfig = Field(default_factory=RekordboxConfig)
    database: DatabaseConfig = Field(default_factory=DatabaseConfig)
    tracklists_1001: Tracklists1001Config = Field(default_factory=Tracklists1001Config)
    playwright: PlaywrightConfig = Field(default_factory=PlaywrightConfig)
    decisions: DecisionsConfig = Field(default_factory=DecisionsConfig)
    tidal: TidalConfig = Field(default_factory=TidalConfig)
    api: ApiConfig = Field(default_factory=ApiConfig)


def load_config(path: Path | None = None) -> AppConfig:
    """Load config from the given path, CRATE_DIGGER_CONFIG or ./config.yaml."""
    config_path = path or Path(os.environ.get("CRATE_DIGGER_CONFIG", "config.yaml"))
    raw = {}
    if config_path.exists():
        raw = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    config = AppConfig.model_validate(raw)
    set_preserved_duos(config.library.preserved_duos)
    return config
