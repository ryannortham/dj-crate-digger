from __future__ import annotations

import time
from pathlib import Path

import pytest
from auth_helpers import create_owner_app as create_app
from conftest import add_set, cache_assessments
from fastapi.testclient import TestClient

from crate_digger.app.config import AppConfig
from crate_digger.app.services import Services

AUTH = {"Authorization": "Bearer secret"}
MCP = AUTH | {"Accept": "application/json, text/event-stream"}


def test_run_filters_search_full_history_and_keep_cursor_pagination(tmp_path):
    services = Services(AppConfig.model_validate({"database": {"path": str(tmp_path / "db")}}))
    with services.db.connect() as conn:
        expected = []
        for result, status, params in (
            ({"status": "partial"}, "failed", {"provider": "catalogue"}),
            ({"enrichment": {"failed": 1, "providers": {"catalogue": {}}}}, "done", {}),
            ({"sources": {"catalogue": {"status": "blocked"}}}, "blocked", {}),
        ):
            run_id = services.db.runs.start(conn, "links-match", params)
            services.db.runs.finish(conn, run_id, status, result)
            expected.append(run_id)
        for _ in range(45):
            run_id = services.db.runs.start(conn, "sync", {})
            services.db.runs.finish(conn, run_id, "done")
    with TestClient(create_app(services, token="secret")) as client:
        query = {"kind": "links-match", "integration": "catalogue", "status": "issues"}
        assert client.get("/api/runs", params=query).status_code == 401
        first = client.get("/api/runs", headers=AUTH, params=query | {"limit": 1}).json()
        assert [run["id"] for run in first] == [expected[-1]]
        with services.db.connect() as conn:
            run_id = services.db.runs.start(conn, "links-match", {"provider": "catalogue"})
            services.db.runs.finish(conn, run_id, "failed")
            retry = services.db.runs.start(conn, "assessments-retry", {})
            services.db.runs.finish(conn, retry, "failed")
            cancelled = services.db.runs.start(conn, "assessments-retry", {})
            services.db.runs.finish(conn, cancelled, "failed", {"cancelled": True})
        incomplete = client.get(
            "/api/runs?status=incomplete", headers=AUTH | {"Prefer": "return=minimal"}
        ).json()
        assert [run["id"] for run in incomplete] == [retry, expected[0]]
        rest = client.get(
            "/api/runs", headers=AUTH, params=query | {"before": first[0]["id"]}
        ).json()
        assert [run["id"] for run in rest] == expected[-2::-1]
        done = client.get("/api/runs", headers=AUTH, params=query | {"status": "done"}).json()
        assert [run["id"] for run in done] == [expected[1]]
        assert (
            client.get(
                "/api/runs", headers=AUTH, params=query | {"integration": "catalogue' OR 1=1 --"}
            ).json()
            == []
        )
        assert (
            client.get("/api/runs", headers=AUTH, params={"status": "partial"}).status_code == 422
        )


def test_run_integration_filter_uses_recorded_scope(tmp_path):
    services = Services(AppConfig.model_validate({"database": {"path": str(tmp_path / "db")}}))
    scopes = [
        ({"name": "catalogue"}, {}),
        ({"source": "catalogue"}, {}),
        ({}, {"name": "catalogue"}),
        ({}, {"providers": {"catalogue": {}}}),
        ({}, {"collections": {"catalogue": {}}}),
        ({}, {"collection": {"collections": {"catalogue": {}}}}),
        ({}, {"tracklists": {"sources": {"catalogue": {}}}}),
    ]
    with services.db.connect() as conn:
        expected = []
        for params, result in scopes:
            run_id = services.db.runs.start(conn, "historical-action", params)
            services.db.runs.finish(conn, run_id, "done", result)
            expected.append(run_id)
    with TestClient(create_app(services, token="secret")) as client:
        rows = client.get("/api/runs?integration=catalogue", headers=AUTH).json()
        assert [row["id"] for row in rows] == expected[::-1]
        assert client.get("/api/runs?integration=other", headers=AUTH).json() == []


def test_run_filters_accept_multiple_values_with_or_within_and_across_groups(tmp_path):
    services = Services(AppConfig.model_validate({"database": {"path": str(tmp_path / "db")}}))
    with services.db.connect() as conn:
        ids = []
        for kind, status, provider, result in [
            ("links-match", "failed", "catalogue", {}),
            ("integrations-check", "blocked", "archive", {}),
            ("links-match", "done", "catalogue", {"enrichment": {"failed": 1}}),
            ("sync", "failed", "catalogue", {}),
            ("links-match", "blocked", "other", {}),
        ]:
            run_id = services.db.runs.start(conn, kind, {"provider": provider})
            services.db.runs.finish(conn, run_id, status, result)
            ids.append(run_id)
    with TestClient(create_app(services, token="secret")) as client:
        query = [
            ("kind", "links-match"),
            ("kind", "integrations-check"),
            ("status", "failed"),
            ("status", "blocked"),
            ("integration", "catalogue"),
            ("integration", "archive"),
        ]
        first = client.get("/api/runs", headers=AUTH, params=[*query, ("limit", "1")])
        assert first.status_code == 200
        assert [row["id"] for row in first.json()] == [ids[1]]
        rest = client.get("/api/runs", headers=AUTH, params=[*query, ("before", str(ids[1]))])
        assert [row["id"] for row in rest.json()] == [ids[0]]
        overlap = client.get(
            "/api/runs",
            headers=AUTH,
            params=[
                ("kind", "links-match"),
                ("status", "issues"),
                ("status", "done"),
                ("integration", "catalogue"),
                ("integration", "catalogue' OR 1=1 --"),
            ],
        )
        assert [row["id"] for row in overlap.json()] == [ids[2], ids[0]]
        assert (
            client.get(
                "/api/runs", headers=AUTH, params=[("status", "done"), ("status", "partial")]
            ).status_code
            == 422
        )
        assert (
            client.get(
                "/api/runs", headers=AUTH, params=[("kind", "sync"), ("kind", "")]
            ).status_code
            == 422
        )


def test_run_history_pages_remain_stable_when_new_tasks_arrive(tmp_path):
    services = Services(AppConfig.model_validate({"database": {"path": str(tmp_path / "db")}}))
    with services.db.connect() as conn:
        for _ in range(45):
            run_id = services.db.runs.start(conn, "sync", {})
            services.db.runs.finish(conn, run_id, "done")
    with TestClient(create_app(services, token="secret")) as client:
        assert client.get("/api/runs?before=26").status_code == 401
        first = client.get("/api/runs", headers=AUTH).json()
        assert [run["id"] for run in first] == list(range(45, 25, -1))
        with services.db.connect() as conn:
            run_id = services.db.runs.start(conn, "sync", {})
            services.db.runs.finish(conn, run_id, "done")
        second = client.get("/api/runs?before=26", headers=AUTH).json()
        third = client.get("/api/runs?before=6", headers=AUTH).json()
        assert [run["id"] for run in second + third] == list(range(25, 0, -1))
        assert client.get("/api/runs?before=1", headers=AUTH).json() == []
        assert client.get("/api/runs?before=0", headers=AUTH).status_code == 422
        assert client.get("/api/runs?limit=0", headers=AUTH).status_code == 422


def test_diagnostics_are_authenticated_and_readable_over_api_and_mcp(client: TestClient) -> None:
    assert client.get("/api/diagnostics").status_code == 401
    report = client.get("/api/diagnostics", headers=AUTH)
    assert report.status_code == 200 and report.json()["status"] == "ok"
    response = mcp(client, "tools/call", {"name": "diagnostics_show", "arguments": {}}).json()
    assert response["result"]["structuredContent"] == report.json()


def test_api_reads_saved_events_after_application_restart(tmp_path, monkeypatch) -> None:
    services = Services(AppConfig.model_validate({"database": {"path": str(tmp_path / "db")}}))

    def fetch(progress):
        progress("set_loading", {"url": "https://example.test/failed"})
        raise RuntimeError("Readable source failure")

    monkeypatch.setattr(services, "tracklists_fetch", fetch)
    with TestClient(create_app(services, token="secret")) as first:
        run = first.post("/api/runs", headers=AUTH, json={"kind": "tracklists-fetch"}).json()
        run = finished_run(first, run)
    with TestClient(create_app(Services(services.config), token="secret")) as restarted:
        restored = restarted.get(f"/api/runs/{run['id']}", headers=AUTH).json()
        assert restored == run
        assert restored["events"][1]["event"] == "set_loading"
        assert "Readable source failure" in restored["events"][-1]["line"]


def test_missing_token_is_generated_once_and_kept_private(tmp_path: Path) -> None:
    from crate_digger.app.auth import InstanceKey

    services = Services(AppConfig(database={"path": tmp_path / "app.db"}))
    key = InstanceKey(services.db, None)
    token = key.reveal()
    assert len(token) >= 32
    assert InstanceKey(services.db, None).reveal() == token
    assert key.path.stat().st_mode & 0o777 == 0o600


@pytest.fixture
def client(tmp_path: Path):
    services = Services(AppConfig.model_validate({"database": {"path": str(tmp_path / "db")}}))
    add_set(services.db, "https://example.test/1", ["DJ One"], ["Artist - Track"])
    cache_assessments(services)
    with TestClient(create_app(services, token="secret")) as test_client:
        yield test_client


def mcp(client: TestClient, method: str, params: dict, headers: dict = MCP):
    body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
    return client.post("/mcp", headers=headers, json=body)


def test_retired_taste_text_is_omitted_and_rejected(client: TestClient) -> None:
    before = client.get("/api/settings", headers=AUTH).json()
    for key in ("notes", "more_of", "less_of"):
        assert key not in before
        response = client.patch("/api/settings", headers=AUTH, json={key: "New guidance"})
        assert response.status_code == 422, key
        assert client.get("/api/settings", headers=AUTH).json() == before, key
    assert "notes" not in client.get("/api/status", headers=AUTH).json()


def test_token_is_required_except_for_health_and_page(client: TestClient) -> None:
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/").status_code == 200
    assert client.get("/api/queue").status_code == 401
    assert client.get("/api/queue", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert mcp(client, "tools/list", {}, {"Accept": MCP["Accept"]}).status_code == 401


def test_browser_connects_only_after_owner_login(client: TestClient) -> None:
    from auth_helpers import ORIGIN, PASSWORD

    response = client.get("/")
    assert "set-cookie" not in response.headers
    csrf = client.get("/api/auth/state").json()["csrf"]
    response = client.post(
        "/api/auth/login",
        headers={"Origin": ORIGIN, "X-CSRF-Token": csrf},
        json={"username": "owner", "password": PASSWORD},
    )
    assert response.status_code == 200
    cookie = response.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=lax" in cookie
    assert "secret" not in cookie
    web = {"Origin": ORIGIN, "X-CSRF-Token": response.json()["csrf"]}
    assert client.get("/api/queue", headers=web).status_code == 200
    assert (
        client.patch(
            "/api/settings", headers=web, json={"freshness_half_life_days": 25}
        ).status_code
        == 200
    )
    assert client.patch("/api/settings", json={"freshness_half_life_days": 25}).status_code == 403
    assert mcp(client, "tools/list", {}, web | {"Accept": MCP["Accept"]}).status_code == 401
    client.cookies.clear()
    assert client.get("/api/queue", headers=web).status_code == 401


def test_queue_review_and_settings_round_trip(client: TestClient) -> None:
    item = client.get("/api/queue", headers=AUTH).json()["items"][0]
    reviewed = client.post(
        f"/api/tracks/{item['track_id']}/review", headers=AUTH, json={"verdict": "up"}
    )

    assert reviewed.status_code == 200
    assert client.get("/api/queue", headers=AUTH).json()["items"] == []
    assert (
        client.patch(
            "/api/settings", headers=AUTH, json={"freshness_half_life_days": -1}
        ).status_code
        == 422
    )
    assert client.get("/api/tracks/999", headers=AUTH).status_code == 404


def test_retired_traits_are_unavailable(client: TestClient) -> None:
    settings = client.get("/api/settings", headers=AUTH).json()
    assert "trait_scale" not in settings
    assert "traits" not in client.get("/api/status", headers=AUTH).json()
    assert client.get("/api/traits", headers=AUTH).status_code == 404
    assert client.put("/api/traits/vocals", headers=AUTH, json={}).status_code == 404
    assert client.delete("/api/traits/vocals", headers=AUTH).status_code == 404
    response = client.patch("/api/settings", headers=AUTH, json={"trait_scale": 2})
    assert response.status_code == 422
    assert client.get("/api/settings", headers=AUTH).json() == settings


def test_runs_start_report_and_reject_unknown_kinds(client: TestClient) -> None:
    params = {"text": "Artist - Other", "title": "Me @ Home"}
    run = client.post("/api/runs", headers=AUTH, json={"kind": "tracklists-add", "params": params})
    while run.json()["status"] == "running":
        run = client.get(f"/api/runs/{run.json()['id']}", headers=AUTH)

    assert run.json()["status"] == "done" and run.json()["result"]["tracks"] == 1
    assert client.get("/api/runs", headers=AUTH).json()[0]["kind"] == "tracklists-add"
    assert client.get("/api/tracklists", headers=AUTH).json()[0]["title"] == "Me @ Home"
    bad_kind = client.post("/api/runs", headers=AUTH, json={"kind": "dig"})
    bad_param = client.post(
        "/api/runs", headers=AUTH, json={"kind": "tracklists-add", "params": {"limit": 1}}
    )
    assert bad_kind.status_code == 422 and bad_param.status_code == 422
    assert client.get("/api/runs/999", headers=AUTH).status_code == 404


def test_search_target_settings_are_shared_by_api_and_mcp(client: TestClient) -> None:
    changed = client.patch(
        "/api/settings", headers=AUTH, json={"search_target_exploration_share": 0.37}
    )
    assert changed.status_code == 200
    settings = mcp(client, "tools/call", {"name": "settings_list", "arguments": {}}).json()
    values = settings["result"]["structuredContent"]
    assert values["search_target_exploration_share"] == 0.37
    assert not any(key.startswith("anchor_") for key in values)
    assert (
        client.patch(
            "/api/settings", headers=AUTH, json={"anchor_exploration_share": 0.4}
        ).status_code
        == 422
    )


def test_mcp_lists_tools_and_reads_the_queue(client: TestClient) -> None:
    init = mcp(
        client,
        "initialize",
        {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "t", "version": "1"},
        },
    )
    tools = mcp(client, "tools/list", {}).json()["result"]["tools"]
    call = mcp(client, "tools/call", {"name": "queue_list", "arguments": {"limit": 1}}).json()

    assert init.status_code == 200
    read_only = {tool["name"] for tool in tools if tool["annotations"].get("readOnlyHint")}
    assert read_only == {
        "collection_hosts_list",
        "downloads_list",
        "downloads_show",
        "affinities_show",
        "digs_show",
        "assessments_show",
        "artwork_show",
        "diagnostics_show",
        "outcomes_history",
        "status",
        "integrations_list",
        "feeds_list",
        "queue_list",
        "tracks_show",
        "tracks_reviewed",
        "tracks_history",
        "people_list",
        "names_list",
        "genres_list",
        "people_search",
        "people_history",
        "people_show",
        "tracklists_list",
        "prefs_list",
        "settings_list",
        "runs_list",
        "runs_show",
    }
    assert {tool["name"] for tool in tools} - read_only == {
        "downloads_add",
        "downloads_retry",
        "downloads_cancel",
        "runs_cancel",
        "genres_set",
        "genres_remove",
        "genres_import",
        "genres_enrich",
        "genres_recompute",
        "tracks_genre",
        "names_set",
        "names_remove",
        "affinities_set",
        "affinities_step",
        "digs_prepare",
        "digs_add",
        "people_add",
        "digs_remove",
        "digs_review",
        "digs_start",
        "artwork_enrich",
        "integrations_configure",
        "integrations_check",
        "outcomes_display",
        "tracks_review",
        "prefs_set",
        "prefs_remove",
        "feeds_follow",
        "feeds_unfollow",
        "sync",
        "collection_sync",
        "tracklists_fetch",
        "tracklists_add",
        "model_train",
        "assessments_retry",
        "model_eval",
        "links_match",
        "links_backfill",
        "identity_repair",
    }
    assert call["result"]["structuredContent"]["items"][0]["artist"] == "Artist"


def finished_run(client: TestClient, run: dict) -> dict:
    deadline = time.monotonic() + 5
    while run["status"] == "running" and time.monotonic() < deadline:
        time.sleep(0.01)
        run = client.get(f"/api/runs/{run['id']}", headers=AUTH).json()
    assert run["status"] != "running", run
    return run


def test_mcp_review_history_remains_available(client: TestClient) -> None:
    history = mcp(client, "tools/call", {"name": "tracks_history", "arguments": {}}).json()
    assert history["result"]["structuredContent"]["total"] == 0
    tools = mcp(client, "tools/list", {}).json()["result"]["tools"]
    queue = next(tool for tool in tools if tool["name"] == "queue_list")
    assert "intent" not in queue["inputSchema"]["properties"]
    review = next(tool for tool in tools if tool["name"] == "tracks_review")
    assert not review["annotations"].get("idempotentHint", False)


def test_identity_preview_and_repair_run(client: TestClient) -> None:
    assert client.get("/api/identity/repair").status_code == 401
    preview = client.get("/api/identity/repair", headers=AUTH)
    assert preview.status_code == 200 and preview.json()["dry_run"]
    assert client.get("/api/runs", headers=AUTH).json() == []
    tool = mcp(client, "tools/call", {"name": "identity_repair", "arguments": {}}).json()
    assert "error" not in tool
    run = client.post(
        "/api/runs", headers=AUTH, json={"kind": "identity-repair", "params": {"dry_run": False}}
    ).json()
    deadline = time.monotonic() + 5
    while run["status"] == "running" and time.monotonic() < deadline:
        time.sleep(0.01)
        run = client.get(f"/api/runs/{run['id']}", headers=AUTH).json()
    assert run["status"] == "done", run
    assert run["result"]["applied"] and Path(run["result"]["backup"]).is_file()


def test_web_queue_uses_cache_only(client, monkeypatch):
    from crate_digger.app.services import Services

    original = Services.queue_list
    seen = []

    def queue(self, *args, **kwargs):
        seen.append(kwargs.get("offline"))
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Services, "queue_list", queue)
    assert client.get("/api/queue", headers=AUTH).status_code == 200
    assert seen == [True]


def test_track_search_filters_before_pagination_without_assessment_calls(tmp_path, monkeypatch):
    services = Services(AppConfig.model_validate({"database": {"path": str(tmp_path / "db")}}))
    add_set(
        services.db,
        "https://test/search",
        ["Selector"],
        [f"Producer {i} - Find {i}" for i in range(60)],
    )
    cache_assessments(services)
    ranked = services.queue_list(offline=True)["items"]
    target = ranked[-1]

    def forbidden(*args, **kwargs):
        pytest.fail("Searching tracks must not make assessment calls")

    monkeypatch.setattr("conftest.FakeApi.__call__", forbidden)
    with TestClient(create_app(services, token="secret")) as client:
        for query in [target["title"].upper(), target["artist"].upper()]:
            result = client.get(
                "/api/queue",
                params={"search": f" {query} ", "limit": 1},
                headers=AUTH,
            ).json()
            assert result["total"] == 1
            assert result["items"][0]["track_id"] == target["track_id"]
        services.tracks_review(target["track_id"], "up")
        services.tracks_review(ranked[0]["track_id"], "down")
        result = client.get(
            "/api/tracks/reviewed",
            params={"search": target["title"].upper(), "limit": 1},
            headers=AUTH,
        ).json()
        assert result["total"] == 1
        assert result["items"][0]["track_id"] == target["track_id"]
        empty = client.get(
            "/api/queue",
            params={"search": "nonexistent"},
            headers=AUTH,
        ).json()
        assert empty["total"] == 0 and empty["items"] == []


def test_current_ranking_pages_cover_all_candidates_without_read_writes(tmp_path):
    services = Services(AppConfig.model_validate({"database": {"path": str(tmp_path / "db")}}))
    add_set(
        services.db, "https://test/all", ["Selector"], [f"Producer {i} - Track" for i in range(121)]
    )
    cache_assessments(services)
    app = create_app(services, token="secret")
    with TestClient(app) as client:
        # Startup prepares the library index. Paginating the running API stays read-only.
        with services.db.read() as conn:
            before = list(conn.iterdump())
        pages = [
            client.get(f"/api/queue?limit=50&offset={offset}", headers=AUTH).json()
            for offset in (0, 50, 100)
        ]
        items = [item for page in pages for item in page["items"]]
        assert [len(page["items"]) for page in pages] == [50, 50, 21]
        assert all(page["total"] == 121 and page["exploration"] == 0 for page in pages)
        assert len({item["track_id"] for item in items}) == 121
        assert [item["rank"] for item in items] == list(range(1, 122))
        assert items == services.queue_list(offline=True)["items"]
        for query in ("limit=0", "limit=201", "offset=-1"):
            assert client.get(f"/api/queue?{query}", headers=AUTH).status_code == 422
        with services.db.read() as conn:
            assert list(conn.iterdump()) == before
        first_id = items[0]["track_id"]
        assert (
            client.post(
                f"/api/tracks/{first_id}/review", headers=AUTH, json={"verdict": "down"}
            ).status_code
            == 200
        )
        updated = client.get("/api/queue", headers=AUTH).json()
        assert updated["total"] == 120
        assert first_id not in {item["track_id"] for item in updated["items"]}
        assert (
            client.post(
                f"/api/tracks/{first_id}/review", headers=AUTH, json={"verdict": "clear"}
            ).status_code
            == 200
        )
        restored = client.get("/api/queue", headers=AUTH).json()
        assert restored["total"] == 121
        assert [i["track_id"] for i in restored["items"]] == [i["track_id"] for i in items[:50]]


def test_saved_history_endpoints_and_tools_are_removed(client):
    for path in ("/api/crates", "/api/crates/1", "/crates/1"):
        assert client.get(path, headers=AUTH).status_code == 404
    response = client.post("/api/runs", headers=AUTH, json={"kind": "crates-create", "params": {}})
    assert response.status_code == 422
    listed = mcp(client, "tools/list", {}).json()["result"]["tools"]
    assert not {"crates_list", "crates_show", "crates_create"} & {t["name"] for t in listed}
    review = next(t for t in listed if t["name"] == "tracks_review")
    assert "crate_id" not in review["inputSchema"]["properties"]
    assert client.get("/api/queue?intent=sunset", headers=AUTH).status_code == 422
