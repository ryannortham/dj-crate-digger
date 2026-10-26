from __future__ import annotations

import json
import sqlite3
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from crate_digger.text.timeutil import now


class TasteSettings(BaseModel):
    """Owner-editable taste settings, with discovery notes for new installations."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    # Explicit rollout: existing installations keep their scores until validated activation.
    taste_model: Literal["legacy", "activity", "artist"] = "legacy"
    assessment_refresh_limit: int = Field(default=500, ge=0, le=10000)
    context_collection_examples: int = Field(default=500, ge=1, le=5000)
    context_review_examples: int = Field(default=200, ge=2, le=1000)
    context_history_sessions: int = Field(default=100, ge=1, le=1000)
    context_max_bytes: int = Field(default=128000, ge=4096, le=1000000)
    activity_session_half_life: float = Field(default=8.0, ge=1.0, le=1000)
    activity_addition_half_life: float = Field(default=30.0, ge=1.0, le=10000)
    activity_session_prior: float = Field(default=2.0, ge=1.0, le=100.0)
    activity_established_share: float = Field(default=0.2, ge=0.0, le=0.5)
    # Retained for stored-settings compatibility; single-score ranking does not use this.
    fit_evidence_threshold: float = Field(default=0.5, ge=0.0, le=1.0)
    remixer_adjustments: dict[str, float] = Field(
        default_factory=lambda: {"less": -1.0, "more": 0.5, "favourite": 1.0}
    )
    notes: str = (
        "Find music new to me using my collection and listening history as the main evidence "
        "of fit. Familiar artists alone are weak support. Disfavour mainstream crossover hits "
        "and familiar-hit reworks without broadly penalising artists I collect. Prefer relevant "
        "discoveries over redundant versions; novelty alone is insufficient."
    )
    more_of: str = ""
    less_of: str = ""
    # Legacy saved selections only; the current ranked list has no size or exploration quota.
    queue_size: int = Field(default=30, ge=1, le=500)
    exploration_share: float = Field(default=0.10, ge=0.0, le=0.5)
    # None means on whenever the judge backend is available, e.g. its API key is set.
    judge_enabled: bool | None = None
    dismissed_weight: float = Field(default=0.3, ge=0.0, le=1.0)
    # Retained for saved-settings compatibility; popularity is now an explicit preference.
    popularity_max_contribution: float = Field(default=0.5, ge=0.0, le=10.0)
    # Negative penalises widely played tracks; positive favours them; zero ignores plays.
    popularity_preference: float = Field(default=0.0, ge=-1.0, le=1.0)
    # Score adjustments (logits) for producer preferences; block always excludes.
    producer_adjustments: dict[str, float] = Field(
        default_factory=lambda: {"less": -1.0, "more": 0.5, "favourite": 1.0}
    )
    # Score adjustments (logits) for DJs who played the track; a blocked DJ's sets are ignored.
    dj_adjustments: dict[str, float] = Field(
        default_factory=lambda: {"less": -0.5, "more": 0.15, "favourite": 0.25}
    )
    intent_weight: float = Field(default=2.0, ge=0.0, le=10.0)
    # Strength is independent of decay speed; a zero half-life switches the boost off.
    freshness_weight: float = Field(default=1.0, ge=0.0, le=10.0)
    freshness_half_life_days: int = Field(default=180, ge=0, le=3650)
    # Reported yield is shrunk towards the average; fallback rewards observed finds only.
    search_target_good_fit: float = Field(default=0.75, ge=0.0, le=1.0)
    search_target_prior_sets: float = Field(default=3.0, ge=0.0, le=50.0)
    search_target_exploration_share: float = Field(default=0.2, ge=0.0, le=0.5)
    # Added once to the local search score by DJ preference.
    search_target_dj_adjustments: dict[str, float] = Field(
        default_factory=lambda: {"less": -0.5, "more": 0.5, "favourite": 1.0}
    )


class SettingsRepository:
    def taste(self, conn: sqlite3.Connection) -> TasteSettings:
        rows = conn.execute("SELECT key, value FROM settings").fetchall()
        fields = TasteSettings.model_fields
        stored = {row["key"]: json.loads(row["value"]) for row in rows if row["key"] in fields}
        # Existing databases without saved notes retain their original blank taste card.
        stored.setdefault("notes", "")
        return TasteSettings.model_validate(stored)

    def set_taste(self, conn: sqlite3.Connection, key: str, value: Any) -> TasteSettings:
        settings = self.taste(conn)
        if key not in TasteSettings.model_fields:
            raise ValueError(f"unknown setting {key!r}")
        setattr(settings, key, value)
        self.put(conn, key, getattr(settings, key))
        return settings

    def get(self, conn: sqlite3.Connection, key: str, default: Any = None) -> Any:
        row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return json.loads(row["value"]) if row else default

    def put(self, conn: sqlite3.Connection, key: str, value: Any) -> None:
        conn.execute(
            """
            INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?)
            ON CONFLICT (key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
            """,
            (key, json.dumps(value), now()),
        )
