from pathlib import Path
from types import SimpleNamespace

import httpx
from auth_helpers import create_owner_app as create_app
from fastapi.testclient import TestClient
from web_helpers import fulfil_web_response, web_assets

from crate_digger.app.config import AppConfig
from crate_digger.app.services import Services
from crate_digger.interfaces.api.app import STATIC


def test_browser_asset_snapshot_keeps_lazy_chunks_across_rebuilds(
    tmp_path: Path, monkeypatch
) -> None:
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text('<script src="/assets/original.js"></script>')
    chunk = tmp_path / "assets" / "original.js"
    chunk.write_bytes(b"original bundle")
    snapshot = web_assets(tmp_path)
    chunk.unlink()
    (tmp_path / "index.html").write_text('<script src="/assets/rebuilt.js"></script>')
    (tmp_path / "assets" / "rebuilt.js").write_bytes(b"rebuilt bundle")

    assert web_assets(tmp_path) is snapshot
    assert snapshot["/assets/original.js"] == b"original bundle"
    assert b"/assets/original.js" in snapshot["/index.html"]
    assert "/assets/rebuilt.js" not in snapshot

    monkeypatch.setattr("web_helpers.web_assets", lambda: snapshot)
    replies = []
    route = SimpleNamespace(
        request=SimpleNamespace(url="http://crate.test/"),
        fulfill=lambda **values: replies.append(values),
    )
    response = httpx.Response(
        200,
        content=(tmp_path / "index.html").read_bytes(),
        headers={"set-cookie": "session=fixture", "content-type": "text/html"},
    )
    fulfil_web_response(route, response)
    assert replies[-1]["body"] == snapshot["/index.html"]
    assert replies[-1]["headers"]["set-cookie"] == "session=fixture"
    assert "content-length" not in replies[-1]["headers"]
    route.request.url = "http://crate.test/assets/original.js"
    fulfil_web_response(route, httpx.Response(404))
    assert replies[-1]["body"] == b"original bundle"
    assert replies[-1].get("status", 200) == 200


def test_browser_response_bridge_preserves_api_errors_and_explicit_failures():
    replies = []
    route = SimpleNamespace(
        request=SimpleNamespace(url="http://crate.test/api/genres"),
        fulfill=lambda **values: replies.append(values),
    )
    response = httpx.Response(422, json={"detail": "Invalid genre"})
    fulfil_web_response(route, response)
    assert replies[-1]["status"] == 422
    assert replies[-1]["body"] == response.content
    fulfil_web_response(route, response, status=500)
    assert replies[-1]["status"] == 500


def test_public_app_assets_do_not_expose_authenticated_interfaces(tmp_path: Path) -> None:
    services = Services(AppConfig.model_validate({"database": {"path": str(tmp_path / "db")}}))
    with TestClient(create_app(services, token="secret")) as client:
        assert client.get("/").status_code == 200
        assert client.get("/legacy").status_code == 401
        assert not (STATIC / "legacy.html").exists()
        assets = list((STATIC / "assets").glob("*"))
        assert assets, "Build the frontend before running the API tests"
        for asset in assets:
            response = client.get(f"/assets/{asset.name}")
            assert response.status_code == 200
            assert response.content == asset.read_bytes()
        for path in ("/api/status", "/api/queue", "/mcp", "/openapi.json", "/assets-other"):
            assert client.get(path).status_code == 401
        assert client.get("/assets/missing.js").status_code == 404
        assert client.get("/assets/%2e%2e/app.py").status_code == 404
