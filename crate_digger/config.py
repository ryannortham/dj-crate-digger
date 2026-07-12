from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field, model_validator


class LibraryConfig(BaseModel):
    music_path: Path = Field(default_factory=lambda: Path.home() / "Music" / "Collection")
    rekordbox_ignored_artists: list[str] = Field(
        default_factory=lambda: ["Loopmasters", "rekordbox"]
    )
    rekordbox_ignored_genres: list[str] = Field(default_factory=lambda: ["Loop Samples"])
    extensions: list[str] = Field(default_factory=lambda: [".m4a", ".mp4", ".flac", ".mp3"])
    preserved_duos: list[str] = Field(default_factory=list)


class RekordboxConfig(BaseModel):
    source: str = "master_db"
    master_db_path: Path = Field(
        default_factory=lambda: Path.home() / "Library" / "Pioneer" / "rekordbox" / "master.db"
    )
    master_db_dir: Path = Field(
        default_factory=lambda: Path.home() / "Library" / "Pioneer" / "rekordbox"
    )
    local_copy_path: Path = Path("./.local/rekordbox/master.db")
    copy_before_read: bool = True
    xml_path: Path = Field(
        default_factory=lambda: Path.home() / "Music" / "rekordbox" / "export.xml"
    )

    @model_validator(mode="after")
    def validate_source(self) -> RekordboxConfig:
        if self.source not in {"master_db", "xml"}:
            raise ValueError("rekordbox.source must be master_db or xml")
        return self


class DatabaseConfig(BaseModel):
    path: Path = Path("./.local/crate_digger.db")


class LLMProviderConfig(BaseModel):
    base_url: str
    model: str
    api_key_env: str


class BifrostConfig(LLMProviderConfig):
    base_url: str = "https://gw.prod.genai.aws.mantel.cloud/openai"
    model: str = "azure/gpt-5.4-mini"
    api_key_env: str = "BIFROST_API_KEY"


class GoogleAIConfig(LLMProviderConfig):
    base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai/"
    model: str = "gemini-1.5-pro"
    api_key_env: str = "GEMINI_API_KEY"


class Tracklists1001Config(BaseModel):
    enabled: bool = False
    mode: str = "playwright"
    max_anchor_artists: int = 25
    max_anchor_backfill_artists: int = 5
    max_tracklists_per_search: int = 1
    max_tracks_per_tracklist: int | None = None
    max_tracklist_age_days: int = 92
    skip_undated_tracklists: bool = False
    skip_known_tracklists: bool = True
    respect_anchor_cooldown: bool = True
    min_anchor_priority: float = 8.5
    max_cooled_down_anchors: int = 50
    anchor_cooldown_productive_hours: int = 12
    anchor_cooldown_empty_hours: int = 72
    anchor_cooldown_error_hours: int = 24
    delay_between_artists_seconds: float = 6.0
    delay_between_tracklists_seconds: float = 3.0
    page_timeout_seconds: float = 45.0
    pause_for_captcha: bool = True
    captcha_wait_timeout_seconds: float = 300.0
    user_data_dir: Path | None = Path("./.local/browser/1001tracklists")
    save_debug_artifacts: bool = True
    debug_dir: Path = Path("./.local/debug/1001tracklists")
    user_agent: str = (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0 Safari/537.36"
    )


class PlaywrightConfig(BaseModel):
    browser: str = "chromium"
    headless: bool = True
    slow_mo_ms: int = 0


class FallbackWeightsConfig(BaseModel):
    sets: float = 30.0
    selectors: float = 30.0
    discovery: float = 10.0
    affinity: float = 30.0


class RuleEngineConfig(BaseModel):
    producer_weight: float = 50.0
    selector_weight: float = 50.0
    overexposed_threshold: int = 5
    nudge_step_points: float = 5.0


class CurationConfig(BaseModel):
    provider: str = "rules_llm"
    max_candidates_per_run: int = 100
    batch_chunk_size: int = 20
    fuzzy_threshold: int = 92
    use_run_context: bool = True
    continue_on_error: bool = True
    save_error_evaluations: bool = True
    context_top_trends: int = 30
    context_top_selectors: int = 25
    context_top_artists: int = 50
    context_top_played_tracks: int = 25
    context_recent_examples: int = 10
    discovery_recent_days: int = 120
    candidate_recent_days: int = 90
    examples_recent_days: int = 180
    rules: RuleEngineConfig = Field(default_factory=RuleEngineConfig)
    fallback_weights: FallbackWeightsConfig = Field(default_factory=FallbackWeightsConfig)


class ReportsConfig(BaseModel):
    queue_gravity_base: float = 1.8
    queue_auto_dismiss_days: int = 90
    investigation_limit: int = 50


class TasteProfileConfig(BaseModel):
    """Human-facing controls used to shape future discovery runs."""

    familiarity: int = Field(default=50, ge=0, le=100)
    selector_trust: int = Field(default=50, ge=0, le=100)
    exposure: int = Field(default=50, ge=0, le=100)
    freshness: int = Field(default=50, ge=0, le=100)


class PriorityWeightsConfig(BaseModel):
    track_count: float = 55.0
    play_count: float = 25.0
    rating: float = 10.0
    lifetime: float = 10.0
    recency: float = 0.0


class PriorityCapsConfig(BaseModel):
    track_count: int = 10
    play_count: int = 20
    rated_tracks: int = 3


class PriorityConfig(BaseModel):
    recent_track_window: int = 100
    weights: PriorityWeightsConfig = Field(default_factory=PriorityWeightsConfig)
    caps: PriorityCapsConfig = Field(default_factory=PriorityCapsConfig)


class DiscogsConfig(BaseModel):
    user_token: str = ""
    enabled: bool = False


class TidalConfig(BaseModel):
    playlist_name: str = "Crate Digger Review"
    playlist_max_tracks: int = 50
    playlist_retention_days: int = 14
    session_path: Path = Path("./.local/tidal-session.json")
    match_threshold: int = 90
    lookup_during_dig: bool = True
    continue_on_error: bool = True
    tidal_search_cooldown_days: int = 1


class AppConfig(BaseModel):
    library: LibraryConfig = Field(default_factory=LibraryConfig)
    rekordbox: RekordboxConfig = Field(default_factory=RekordboxConfig)
    database: DatabaseConfig = Field(default_factory=DatabaseConfig)
    bifrost: BifrostConfig = Field(default_factory=BifrostConfig)
    google_ai: GoogleAIConfig = Field(default_factory=GoogleAIConfig)
    tracklists_1001: Tracklists1001Config = Field(default_factory=Tracklists1001Config)
    playwright: PlaywrightConfig = Field(default_factory=PlaywrightConfig)
    curation: CurationConfig = Field(default_factory=CurationConfig)
    reports: ReportsConfig = Field(default_factory=ReportsConfig)
    taste_profile: TasteProfileConfig = Field(default_factory=TasteProfileConfig)
    priority: PriorityConfig = Field(default_factory=PriorityConfig)
    tidal: TidalConfig = Field(default_factory=TidalConfig)
    discogs: DiscogsConfig = Field(default_factory=DiscogsConfig)


def load_config(path: Path | None = None) -> AppConfig:
    if path:
        config_path = path
    elif os.environ.get("CRATE_DIGGER_CONFIG"):
        config_path = Path(os.environ["CRATE_DIGGER_CONFIG"])
    elif Path("config.yaml").exists():
        config_path = Path("config.yaml")
    else:
        config_path = Path("config.yaml")
    if not config_path.exists():
        config = AppConfig()
    else:
        with config_path.open("r", encoding="utf-8") as handle:
            raw: dict[str, Any] = yaml.safe_load(handle) or {}
        config = AppConfig.model_validate(raw)

    from crate_digger.normalise import set_preserved_duos

    set_preserved_duos(config.library.preserved_duos)

    return config
