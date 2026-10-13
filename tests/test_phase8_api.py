from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from crate_digger import api
from crate_digger.config import build_effective_config
from crate_digger.curation.bifrost import EvidenceScoreOutput
from crate_digger.db import Database
from crate_digger.models import CurationDecision, Discovery
from crate_digger.pipeline import Pipeline


@pytest.fixture
def phase8_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    database_path = tmp_path / "phase8.sqlite"
    config_path = tmp_path / "config.yaml"
    config_path.write_text(f"database:\n  path: {database_path}\n", encoding="utf-8")
    monkeypatch.setenv("CRATE_DIGGER_CONFIG", str(config_path))
    db = Database(database_path)
    db.init()
    with TestClient(api.app) as client:
        yield client, db


def test_entity_role_api_pages_without_silent_cap_and_returns_evidence_contract(
    phase8_client,
) -> None:  # type: ignore[no-untyped-def]
    client, db = phase8_client
    now = datetime.now(UTC).isoformat()
    with db.connect() as conn:
        for index in range(105):
            cursor = conn.execute(
                "INSERT INTO entities (name, canonical_name) VALUES (?, ?)",
                (f"Producer {index:03d}", f"producer {index:03d}"),
            )
            conn.execute(
                """
                INSERT INTO entity_roles (
                    entity_id, role, source, created_at, updated_at, lifecycle_status,
                    first_seen_at, last_seen_at
                ) VALUES (?, 'producer', 'manual', ?, ?, 'active', ?, ?)
                """,
                (cursor.lastrowid, now, now, now, now),
            )
        conn.execute(
            "UPDATE entity_roles SET lifecycle_status='inactive' WHERE entity_id=(SELECT id FROM entities WHERE canonical_name='producer 104')"
        )

    first = client.get("/api/v1/entities", params={"role": "producer", "limit": 50})
    second = client.get("/api/v1/entities", params={"role": "producer", "limit": 50, "offset": 50})
    final = client.get("/api/v1/entities", params={"role": "producer", "limit": 50, "offset": 100})

    assert first.status_code == 200
    assert first.json()["total"] == 104
    assert len(first.json()["entities"]) == 50
    assert len(second.json()["entities"]) == 50
    assert len(final.json()["entities"]) == 4
    assert final.json()["has_more"] is False
    entity = first.json()["entities"][0]
    assert entity["state"] == "uncalibrated"
    assert entity["preference"] == "default"
    assert entity["components"]["recent_depth"] == 0
    assert entity["components"]["review"] == 0
    assert entity["provenance"] == {"evidence_count": 0, "sources": []}
    assert entity["lifecycle"]["status"] == "active"
    assert entity["explanation"]

    inactive = client.get(
        "/api/v1/entities",
        params={"role": "producer", "lifecycle": "inactive", "query": "104"},
    ).json()
    assert inactive["total"] == 1
    assert inactive["entities"][0]["name"] == "Producer 104"


def test_entity_role_api_supports_role_specific_state_and_preference_filters(
    phase8_client,
) -> None:  # type: ignore[no-untyped-def]
    client, db = phase8_client
    entity = db.entities.create("Filtered Selector", ["selector"])
    db.entities.set_preference(int(entity["id"]), "selector", "favorite")

    response = client.get(
        "/api/v1/entities",
        params=[
            ("role", "selector"),
            ("state", "uncalibrated"),
            ("preference", "favorite"),
            ("anchor_eligible", "true"),
        ],
    )

    assert response.status_code == 200
    assert response.json()["total"] == 1
    assert response.json()["entities"][0]["preference"] == "favorite"
    assert response.json()["entities"][0]["anchor_eligible"] == 1


def test_queue_api_returns_structured_scorecard_and_cohort_diagnostics(
    phase8_client,
) -> None:  # type: ignore[no-untyped-def]
    client, db = phase8_client
    db.candidates.upsert_discovery(
        Discovery(
            artist="Queue Producer",
            title="Queue Track",
            source="fixture",
            source_url="https://example.test/queue",
            context={"tracklist_title": "Queue Selector @ Club"},
        )
    )
    candidate = db.candidates.unevaluated_candidates(1)[0]
    signal = db.candidates.candidate_signal(candidate["id"], candidate["title"])
    scorecard = db.candidates.candidate_scorecard(
        candidate["id"], signal, 0, {"track": 0, "producer": 0, "selector": 0}
    )
    db.candidates.save_evaluation(
        candidate["id"],
        CurationDecision(
            approved=True,
            score=81,
            reason="Strong normalized evidence.",
            tags=[],
            risk_flags=[],
            scorecard=scorecard,
            prompt_version="phase8-prompt",
            model_id="phase8-model",
            rank=1,
            ordering_rationale="Best producer fit in this closed cohort.",
            material_deviations=["Ranked above a higher-circulation track."],
        ),
    )
    db.soundcloud.save_match(
        int(candidate["id"]),
        "1720290579",
        "expertsonly",
        344,
        "https://www.1001tracklists.com/tracklist/queue.html",
    )

    response = client.get("/api/v1/queue")

    assert response.status_code == 200
    track = response.json()["tracks"][0]
    assert track["scorecard"]["producers"][0]["name"] == "Queue Producer"
    assert track["scorecard"]["selectors"][0]["name"] == "Queue Selector"
    assert track["scorecard"]["circulation"]["band"] == "emerging"
    assert track["scorecard"]["exposure"]["posture"] == "balanced"
    assert track["ordering_rationale"].startswith("Best producer fit")
    assert track["material_deviations"] == ["Ranked above a higher-circulation track."]
    assert track["model_diagnostics"] == {
        "model_id": "phase8-model",
        "prompt_version": "phase8-prompt",
        "fallback": False,
    }
    assert track["soundcloud_track_id"] == "1720290579"
    assert track["soundcloud_account"] == "expertsonly"


def test_evidence_queue_api_marks_exposure_and_returns_metrics(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database_path = tmp_path / "evidence-api.sqlite"
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        f"""
database:
  path: {database_path}
curation:
  policy: evidence_grounded_scorer_v1
  queue_capacity: 1
""",
        encoding="utf-8",
    )
    monkeypatch.setenv("CRATE_DIGGER_CONFIG", str(config_path))
    config = build_effective_config(config_path)
    db = Database(database_path)
    db.init()
    db.candidates.upsert_discovery(
        Discovery(
            artist="API Alignment Artist",
            title="API Alignment Track",
            source="fixture",
            source_url="https://example.test/api-alignment",
        )
    )

    class Scorer:
        model_id = "fixture-gemini"

        def evaluate_scores(self, packets):  # type: ignore[no-untyped-def]
            packet = packets[0]
            candidate_id = int(packet["candidate_id"])
            return {
                candidate_id: EvidenceScoreOutput(
                    candidate_id=candidate_id,
                    score=78,
                    evidence_ids=[f"candidate:{candidate_id}"],
                    reason="Candidate identity evidence supports review.",
                    musical_judgment="Model judgment: useful DJ material.",
                )
            }

    Pipeline(config).curate(curator=Scorer())

    with TestClient(api.app) as client:
        response = client.get("/api/v1/queue")
        with db.connect() as conn:
            cohort_id = conn.execute(
                "SELECT id FROM curation_cohorts ORDER BY id DESC LIMIT 1"
            ).fetchone()["id"]
        metrics = client.get(f"/api/v1/curation/cohorts/{cohort_id}/metrics")

    assert response.status_code == 200
    recommendation = response.json()["tracks"][0]["recommendation"]
    assert recommendation["policy_version"] == "evidence_grounded_scorer_v1"
    assert recommendation["score"] == 78
    assert recommendation["recommendation_score_cutoff"] == 65
    assert recommendation["rank"] == 1
    assert "lane" not in recommendation
    assert "baseline_score" not in recommendation
    assert "modifier" not in recommendation
    assert isinstance(recommendation["evidence"], list)
    assert metrics.status_code == 200
    assert metrics.json()["selected"] == 1
    with db.connect() as conn:
        displayed = conn.execute("SELECT displayed_at FROM recommendation_exposures").fetchone()[
            "displayed_at"
        ]
    assert displayed is not None


def test_run_events_api_returns_durable_log(phase8_client) -> None:  # type: ignore[no-untyped-def]
    client, db = phase8_client
    run_id = db.candidates.start_dig_run()
    db.observability.record_run_event(
        run_id=run_id,
        plan_id=None,
        event_type="curation_progress",
        severity="error",
        payload={"status": "failed", "message": "fixture outage"},
    )
    db.candidates.finish_dig_run(
        run_id,
        "completed_with_warnings",
        "fixture outage",
    )

    response = client.get(f"/api/v1/runs/{run_id}/events")

    assert response.status_code == 200
    assert response.json()["run"]["status"] == "completed_with_warnings"
    assert response.json()["events"][0]["payload"]["message"] == "fixture outage"
