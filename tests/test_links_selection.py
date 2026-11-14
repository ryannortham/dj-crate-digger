import pytest
from auth_helpers import create_owner_app as create_app
from conftest import legacy_track
from fastapi.testclient import TestClient

from crate_digger.app.config import AppConfig
from crate_digger.app.services import Services
from crate_digger.integrations import REGISTRY
from crate_digger.providers.provider import Candidate, Provider, ProviderConfig


@pytest.fixture
def setup(tmp_path, monkeypatch):
    calls = []

    class Store(Provider):
        name = "selection"
        label = "Selection"
        config_model = ProviderConfig
        capabilities = ("links",)

        def search(self, track):
            calls.append(track.title)
            return [Candidate("new", "https://store.test/new", track.title, [track.artist])]

    monkeypatch.setitem(REGISTRY.plugins, ("provider", Store.name), Store)
    svc = Services(
        AppConfig.model_validate(
            {
                "database": {"path": str(tmp_path / "db")},
                "providers": {"selection": {"enabled": True}, "tidal": {"enabled": False}},
            }
        )
    )
    with svc.db.connect() as conn:
        existing = svc.db.tracks.upsert(conn, "Artist", "Existing")
        alias = legacy_track(conn, "Artist", "Existing (Extended Mix)")
        svc.db.tracks.observe(conn, alias, "legacy", "Artist", "Existing (Extended Mix)")
        owned = svc.db.tracks.upsert(conn, "Artist", "Owned", owned=True)
        untouched = svc.db.tracks.upsert(conn, "Artist", "Unselected")
        svc.db.links.set(conn, existing, "selection", "saved", "https://store.test/saved", 100)
    monkeypatch.setattr(
        svc, "_queues", lambda *a, **kw: pytest.fail("Explicit IDs must not read queue")
    )
    return svc, calls, existing, alias, owned, untouched


def test_explicit_missing_only_preserves_success_and_equivalent_recording_even_with_force(setup):
    svc, calls, existing, alias, owned, untouched = setup
    result = svc.links_match(
        "selection", True, track_ids=[existing, alias, owned], missing_only=True
    )
    assert result["providers"]["selection"]["matched"] == 1
    assert calls == ["Owned"]
    with svc.db.read() as conn:
        links = svc.db.links.for_provider(conn, "selection")
        assert links[existing].external_id == "saved" and links[owned].external_id == "new"
        assert alias not in links and untouched not in links


def test_missing_only_all_known_makes_no_provider_calls(setup):
    svc, calls, existing, alias, *_ = setup
    svc.links_match("selection", True, track_ids=[existing, alias], missing_only=True)
    assert calls == []


@pytest.mark.parametrize("ids", [[], [0], [1] * 201, [999999]])
def test_invalid_explicit_selection_rejected_before_provider_calls(setup, ids):
    svc, calls, *_ = setup
    with pytest.raises((ValueError, KeyError)):
        svc.links_match("selection", track_ids=ids, missing_only=True)
    assert calls == []


def test_api_runner_accepts_bounded_explicit_missing_selection(setup):
    svc, calls, existing, alias, owned, *_ = setup
    with TestClient(create_app(svc, token="test")) as client:
        response = client.post(
            "/api/runs",
            headers={"Authorization": "Bearer test"},
            json={
                "kind": "links-match",
                "params": {
                    "provider": "selection",
                    "force": True,
                    "track_ids": [existing, alias, owned],
                    "missing_only": True,
                },
            },
        )
        assert response.status_code == 202, response.text
        import time

        for _ in range(100):
            row = client.get(
                f"/api/runs/{response.json()['id']}", headers={"Authorization": "Bearer test"}
            ).json()
            if row["status"] != "running":
                break
            time.sleep(0.01)
        assert row["status"] == "done", row
        assert calls == ["Owned"]
