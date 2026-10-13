from __future__ import annotations

import os
import warnings
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator


class ConfigModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LibraryConfig(ConfigModel):
    music_path: Path = Field(default_factory=lambda: Path.home() / "Music" / "Collection")
    rekordbox_ignored_artists: list[str] = Field(
        default_factory=lambda: ["Loopmasters", "rekordbox"]
    )
    rekordbox_ignored_genres: list[str] = Field(default_factory=lambda: ["Loop Samples"])
    extensions: list[str] = Field(default_factory=lambda: [".m4a", ".mp4", ".flac", ".mp3"])
    preserved_duos: list[str] = Field(default_factory=list)


class RekordboxConfig(ConfigModel):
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


class DatabaseConfig(ConfigModel):
    path: Path = Path("./.local/crate_digger.db")


class LLMProviderConfig(ConfigModel):
    base_url: str
    model: str
    api_key_env: str
    reasoning_effort: Literal["minimal", "low", "medium", "high"] | None = None
    max_output_tokens: int = Field(default=8192, ge=1024, le=65536)


class BifrostConfig(LLMProviderConfig):
    base_url: str = "https://gw.prod.genai.aws.mantel.cloud/openai"
    model: str = "azure/gpt-5.4-mini"
    api_key_env: str = "BIFROST_API_KEY"


class GoogleAIConfig(LLMProviderConfig):
    base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai/"
    model: str = "gemini-3.6-flash"
    api_key_env: str = "GEMINI_API_KEY"
    reasoning_effort: Literal["minimal", "low", "medium", "high"] | None = "low"
    max_output_tokens: int = 32768


class Tracklists1001Config(ConfigModel):
    enabled: bool = False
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
    anchor_cooldown_productive_hours: int = 168
    anchor_cooldown_empty_hours: int = 336
    anchor_cooldown_error_hours: int = 24
    completed_plan_rotation_window: int = Field(default=3, ge=1)
    max_source_appearances_in_window: int = Field(default=1, ge=1)
    favorite_max_source_appearances_in_window: int = Field(default=2, ge=1)
    delay_between_artists_seconds: float = 6.0
    delay_between_tracklists_seconds: float = 3.0
    page_timeout_seconds: float = 45.0
    pause_for_captcha: bool = True
    captcha_wait_timeout_seconds: float = 300.0
    user_data_dir: Path | None = Path("./.local/browser/1001tracklists")
    save_debug_artifacts: bool = True
    debug_dir: Path = Path("./.local/debug/1001tracklists")
    soundcloud_lookup_during_dig: bool = True
    soundcloud_retry_cooldown_days: int = 1
    user_agent: str = (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0 Safari/537.36"
    )


class PlaywrightConfig(ConfigModel):
    browser: Literal["chromium", "firefox", "webkit"] = "chromium"
    headless: bool = True
    slow_mo_ms: int = 0


class AlignmentWeightsConfig(ConfigModel):
    collection_fit: float = Field(default=0.40, ge=0.0, le=1.0)
    selector_fit: float = Field(default=0.30, ge=0.0, le=1.0)
    circulation_quality: float = Field(default=0.20, ge=0.0, le=1.0)
    feedback_fit: float = Field(default=0.10, ge=0.0, le=1.0)

    @model_validator(mode="after")
    def validate_total(self) -> AlignmentWeightsConfig:
        total = (
            self.collection_fit + self.selector_fit + self.circulation_quality + self.feedback_fit
        )
        if abs(total - 1.0) > 1e-9:
            raise ValueError("curation.alignment.weights must sum to 1.0")
        return self


class RecommendationLaneSharesConfig(ConfigModel):
    collection_aligned: float = Field(default=0.55, ge=0.0, le=1.0)
    trusted_selector: float = Field(default=0.25, ge=0.0, le=1.0)
    adjacent_exploration: float = Field(default=0.15, ge=0.0, le=1.0)
    wildcard_exploration: float = Field(default=0.05, ge=0.0, le=1.0)

    @model_validator(mode="after")
    def validate_total(self) -> RecommendationLaneSharesConfig:
        total = sum(self.model_dump().values())
        if abs(total - 1.0) > 1e-9:
            raise ValueError("curation.alignment.lanes must sum to 1.0")
        return self


class AlignmentPolicyConfig(ConfigModel):
    weights: AlignmentWeightsConfig = Field(default_factory=AlignmentWeightsConfig)
    lanes: RecommendationLaneSharesConfig = Field(default_factory=RecommendationLaneSharesConfig)
    minimum_exploration_share: float = Field(default=0.10, ge=0.0, le=1.0)
    diversity_top_n: int = Field(default=20, ge=0)
    max_primary_producer: int = Field(default=2, ge=1)
    max_selector: int = Field(default=4, ge=1)
    max_source_set: int = Field(default=3, ge=1)
    max_canonical_work: int = Field(default=1, ge=1)


class SelectorRecommendationPolicyConfig(ConfigModel):
    """Bound selector-only recommendations without overriding evidence-backed tracks."""

    max_per_source_set: int = Field(default=3, ge=1, le=50)
    max_per_selector: int = Field(default=4, ge=1, le=50)


class CurationConfig(ConfigModel):
    provider: Literal["bifrost", "google_ai"] = "google_ai"
    policy: Literal["cohort_ranker_v1", "evidence_grounded_scorer_v1"] = "cohort_ranker_v1"
    shadow_policy: Literal["cohort_ranker_v1", "evidence_grounded_scorer_v1"] | None = None
    recommendation_score_cutoff: int = Field(default=65, ge=0, le=100)
    queue_capacity: int = Field(default=50, ge=1, le=500)
    provider_batch_size: int = Field(default=50, ge=1, le=100)
    max_candidates_per_run: int | None = Field(default=None, ge=1, le=100)
    selector_recommendations: SelectorRecommendationPolicyConfig = Field(
        default_factory=SelectorRecommendationPolicyConfig
    )
    alignment: AlignmentPolicyConfig = Field(default_factory=AlignmentPolicyConfig)
    fuzzy_threshold: int = 92
    use_run_context: bool = True
    context_top_trends: int = 30
    context_top_selectors: int = 25
    context_top_artists: int = 50
    context_top_played_tracks: int = 25
    context_recent_examples: int = 10
    discovery_recent_days: int = 120
    candidate_recent_days: int = 90
    examples_recent_days: int = 180

    @model_validator(mode="before")
    @classmethod
    def migrate_legacy_configuration(cls, value: Any) -> Any:
        if not isinstance(value, dict):
            return value
        raw = dict(value)
        policy_aliases = {
            "llm_final_v1": "cohort_ranker_v1",
            "alignment_v2": "evidence_grounded_scorer_v1",
        }
        for field in ("policy", "shadow_policy"):
            legacy_policy = raw.get(field)
            if legacy_policy in policy_aliases:
                warnings.warn(
                    f"curation.{field}={legacy_policy!r} is deprecated; "
                    f"use {policy_aliases[legacy_policy]!r}",
                    DeprecationWarning,
                    stacklevel=2,
                )
                raw[field] = policy_aliases[legacy_policy]
        legacy = raw.get("max_candidates_per_run")
        current = raw.get("provider_batch_size")
        if legacy is not None and current is not None:
            raise ValueError(
                "Use only curation.provider_batch_size; max_candidates_per_run is deprecated"
            )
        if legacy is not None:
            warnings.warn(
                "curation.max_candidates_per_run is deprecated; use provider_batch_size",
                DeprecationWarning,
                stacklevel=2,
            )
            raw["provider_batch_size"] = legacy
            raw["max_candidates_per_run"] = None
        legacy_continue = raw.pop("continue_on_error", None)
        if legacy_continue:
            warnings.warn(
                "curation.continue_on_error is ignored; provider failures now "
                "preserve the existing queue without deterministic fallback scores",
                DeprecationWarning,
                stacklevel=2,
            )
        return raw

    @property
    def effective_provider_batch_size(self) -> int:
        """Honor programmatic legacy assignments for one compatibility release."""
        return self.max_candidates_per_run or self.provider_batch_size


class ReportsConfig(ConfigModel):
    queue_auto_dismiss_days: int = 90
    investigation_limit: int = 50


class TasteProfileConfig(ConfigModel):
    """Human-facing controls used to shape future discovery runs."""

    familiarity: int = Field(default=50, ge=0, le=100)
    selector_trust: int = Field(default=50, ge=0, le=100)
    exposure: int = Field(default=50, ge=0, le=100)
    freshness: int = Field(default=50, ge=0, le=100)


class PriorityWeightsConfig(ConfigModel):
    track_count: float = 55.0
    play_count: float = 25.0
    rating: float = 10.0
    lifetime: float = 10.0
    recency: float = 0.0


class PriorityCapsConfig(ConfigModel):
    track_count: int = 10
    play_count: int = 20
    rated_tracks: int = 3


class PriorityConfig(ConfigModel):
    recent_track_window: int = 100
    weights: PriorityWeightsConfig = Field(default_factory=PriorityWeightsConfig)
    caps: PriorityCapsConfig = Field(default_factory=PriorityCapsConfig)


class DiscogsConfig(ConfigModel):
    enabled: bool = False
    token_env: str = "DISCOGS_USER_TOKEN"

    @property
    def user_token(self) -> str:
        """Read the Discogs token without storing it in configuration."""
        return os.environ.get(self.token_env, "")


class TidalConfig(ConfigModel):
    playlist_name: str = "Crate Digger Review"
    playlist_max_tracks: int = 50
    playlist_retention_days: int = 14
    session_path: Path = Path("./.local/tidal-session.json")
    match_threshold: int = 90
    lookup_during_dig: bool = True
    continue_on_error: bool = True
    tidal_search_cooldown_days: int = 1


class AppConfig(ConfigModel):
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
    """Load and validate file configuration without applying runtime policy."""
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

    return config


def build_effective_config(
    path: Path | None = None,
    overrides: dict[str, Any] | None = None,
) -> AppConfig:
    """Build the single validated configuration snapshot for one operation."""
    from crate_digger.normalise import set_preserved_duos
    from crate_digger.taste import apply_taste_profile

    config = load_config(path)
    apply_taste_profile(config)
    if overrides:
        raw = config.model_dump()
        _merge_config(raw, overrides)
        config = AppConfig.model_validate(raw)
    set_preserved_duos(config.library.preserved_duos)
    return config


def _merge_config(target: dict[str, Any], overrides: dict[str, Any]) -> None:
    for key, value in overrides.items():
        if isinstance(value, dict) and isinstance(target.get(key), dict):
            _merge_config(target[key], value)
        else:
            target[key] = value
