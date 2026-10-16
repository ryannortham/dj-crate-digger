from pathlib import Path

from fastapi.testclient import TestClient

from crate_digger.app.config import AppConfig
from crate_digger.app.services import Services
from crate_digger.interfaces.api.app import STATIC, create_app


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
