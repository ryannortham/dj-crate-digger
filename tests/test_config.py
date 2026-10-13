from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from crate_digger import api
from crate_digger.cli import _pipeline
from crate_digger.config import AppConfig, build_effective_config


def test_effective_config_applies_taste_then_request_overrides(tmp_path: Path) -> None:
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        """
database:
  path: fixture.db
taste_profile:
  familiarity: 0
  freshness: 0
discogs:
  enabled: true
  token_env: FIXTURE_DISCOGS_TOKEN
""",
        encoding="utf-8",
    )

    config = build_effective_config(
        config_path,
        {"tracklists_1001": {"min_anchor_priority": 42, "max_tracklist_age_days": 14}},
    )
    pipeline = _pipeline(config, dry_run=True)

    assert config.tracklists_1001.min_anchor_priority == 42
    assert config.tracklists_1001.max_tracklist_age_days == 14
    assert pipeline.config is config
    assert pipeline.loader is not None
    assert pipeline.loader.config is config.tidal


def test_pipeline_does_not_reload_effective_config(monkeypatch) -> None:
    calls = 0

    def fake_load_config(path=None):  # type: ignore[no-untyped-def]
        nonlocal calls
        calls += 1
        return AppConfig()

    monkeypatch.setattr("crate_digger.config.load_config", fake_load_config)

    config = build_effective_config()
    pipeline = _pipeline(config, dry_run=True)

    assert calls == 1
    assert pipeline.config is config


def test_google_provider_uses_low_effort_gemini_36_flash() -> None:
    app_config = AppConfig()
    config = app_config.google_ai

    assert config.model == "gemini-3.6-flash"
    assert config.reasoning_effort == "low"
    assert config.max_output_tokens == 32768
    assert app_config.curation.provider == "google_ai"
    assert app_config.curation.provider_batch_size == 50
    assert app_config.curation.max_candidates_per_run is None


def test_read_only_pipeline_does_not_require_provider_credentials(monkeypatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    config = AppConfig()

    pipeline = _pipeline(config)

    assert pipeline.curator is None


def test_curation_provider_is_required_only_when_curation_is_requested(
    monkeypatch,
) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    config = AppConfig()

    with pytest.raises(RuntimeError, match="GEMINI_API_KEY"):
        _pipeline(config, with_curator=True)


def test_legacy_policy_names_parse_to_semantic_names() -> None:
    with pytest.warns(DeprecationWarning) as warnings:
        config = AppConfig.model_validate(
            {
                "curation": {
                    "policy": "llm_final_v1",
                    "shadow_policy": "alignment_v2",
                }
            }
        )

    assert len(warnings) == 2
    assert config.curation.policy == "cohort_ranker_v1"
    assert config.curation.shadow_policy == "evidence_grounded_scorer_v1"
    assert "llm_final_v1" not in config.model_dump_json()


def test_config_rejects_legacy_and_current_batch_size_together(tmp_path: Path) -> None:
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        """
curation:
  max_candidates_per_run: 20
  provider_batch_size: 30
""",
        encoding="utf-8",
    )

    with pytest.raises(ValidationError, match="Use only"):
        build_effective_config(config_path)


def test_legacy_batch_size_is_accepted_with_deprecation_warning() -> None:
    with pytest.warns(DeprecationWarning, match="provider_batch_size"):
        config = AppConfig.model_validate({"curation": {"max_candidates_per_run": 17}})

    assert config.curation.provider_batch_size == 17
    assert config.curation.max_candidates_per_run is None


def test_discogs_token_is_read_from_environment(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("FIXTURE_DISCOGS_TOKEN", "replacement-secret")
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        "discogs:\n  enabled: true\n  token_env: FIXTURE_DISCOGS_TOKEN\n",
        encoding="utf-8",
    )

    config = build_effective_config(config_path)

    assert config.discogs.user_token == "replacement-secret"
    assert "replacement-secret" not in config.model_dump_json()


@pytest.mark.parametrize(
    "content, unknown_key",
    [
        ("unexpected: true\n", "unexpected"),
        ("curation:\n  unexpected: true\n", "unexpected"),
        ("priority:\n  weights:\n    unexpected: 1\n", "unexpected"),
    ],
)
def test_config_rejects_unknown_keys_recursively(
    tmp_path: Path, content: str, unknown_key: str
) -> None:
    config_path = tmp_path / "config.yaml"
    config_path.write_text(content, encoding="utf-8")

    with pytest.raises(ValidationError, match=unknown_key):
        build_effective_config(config_path)


def test_config_api_rejects_unknown_keys_without_writing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config_path = tmp_path / "config.yaml"
    config_path.write_text("library:\n  preserved_duos: []\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)

    response = TestClient(api.app).put(
        "/api/v1/config", json={"library": {"preserved_duos": [], "typo": True}}
    )

    assert response.status_code == 422
    assert "typo" not in config_path.read_text(encoding="utf-8")
