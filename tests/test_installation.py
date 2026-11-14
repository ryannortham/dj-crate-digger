"""Disposable cold starts, relocation, persistent settings and missing-volume protection."""

from pathlib import Path

import pytest
import yaml
from auth_helpers import create_owner_app as create_app
from fastapi.testclient import TestClient

from crate_digger.app.auth import InstanceKey
from crate_digger.app.config import load_config
from crate_digger.app.installation import prepare, record
from crate_digger.app.services import Services


def start(path):
    config = prepare(path)
    services = Services(config)
    record(config)
    return services


def test_paths_are_anchored_to_configuration_and_data_not_working_directory(tmp_path, monkeypatch):
    folder = tmp_path / "config"
    folder.mkdir()
    path = folder / "settings.yaml"
    path.write_text(
        yaml.safe_dump(
            {
                "database": {"path": "library/app.db"},
                "providers": {"tidal": {"session_path": "accounts/tidal.json"}},
            }
        )
    )
    original = path.read_bytes()
    data = tmp_path / "state"
    monkeypatch.setenv("CRATE_DIGGER_DATA_DIR", str(data))
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    config = load_config(path)
    assert config.database.path == folder / "library/app.db"
    assert config.providers["tidal"].session_path == folder / "accounts/tidal.json"
    assert config.providers["soundcloud"].session_path == data / "soundcloud-session.json"
    assert config.api.token.files[-1] == data / "secrets/crate_digger_token"
    assert path.read_bytes() == original
    services = Services(config)
    services.integrations_configure("downloader", "streamrip", "quality", 2)
    restarted = load_config(path)
    assert (
        restarted.providers["soundcloud"].session_path
        == config.providers["soundcloud"].session_path
    )
    assert restarted.providers["tidal"].session_path == config.providers["tidal"].session_path
    assert restarted.downloaders["streamrip"].quality == 2


def test_fresh_start_opens_setup_without_credentials_or_network(tmp_path, monkeypatch):
    import httpx

    original_send = httpx.Client.send

    def no_network(self, request, *args, **kwargs):
        if request.url.host == "testserver":
            return original_send(self, request, *args, **kwargs)
        pytest.fail("Cold start must not contact providers")

    monkeypatch.setattr(httpx.Client, "send", no_network)
    monkeypatch.setenv("CRATE_DIGGER_DATA_DIR", str(tmp_path / "data"))
    path = tmp_path / "config/settings.yaml"
    services = start(path)
    token = InstanceKey(services.db, services.config.api.token.read()).reveal()
    assert token
    assert services.config.database.path.is_file()
    assert services.status()["setup"]["needed"]
    # The API adapter shares this state; opening setup makes no provider requests.
    with TestClient(create_app(services)) as client:
        response = client.get("/api/status", headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 200
        assert response.json()["setup"]["needed"]


def test_restart_keeps_configuration_taste_and_generated_token(tmp_path, monkeypatch):
    monkeypatch.setenv("CRATE_DIGGER_DATA_DIR", str(tmp_path / "data"))
    path = tmp_path / "config/settings.yaml"
    services = start(path)
    token = InstanceKey(services.db, services.config.api.token.read()).reveal()
    services.integrations_configure("downloader", "streamrip", "quality", 2)
    with services.db.connect() as conn:
        services.db.settings.set_taste(conn, "freshness_weight", 1.7)
    saved = path.read_bytes()
    restarted = start(path)
    assert InstanceKey(restarted.db, restarted.config.api.token.read()).reveal() == token
    assert restarted.config.downloaders["streamrip"].quality == 2
    assert restarted.settings_list()["freshness_weight"] == 1.7
    assert path.read_bytes() == saved


@pytest.mark.parametrize("missing", ["database", "empty", "data", "configuration"])
def test_missing_established_storage_never_creates_a_fresh_installation(
    tmp_path, monkeypatch, missing
):
    data = tmp_path / "data"
    monkeypatch.setenv("CRATE_DIGGER_DATA_DIR", str(data))
    path = tmp_path / "config/settings.yaml"
    services = start(path)
    if missing in ("database", "empty"):
        services.db.path.unlink()
        if missing == "empty":
            services.db.path.touch()
    elif missing == "data":
        data.rename(tmp_path / "old-data")
        data.mkdir()
    else:
        path.unlink()
    with pytest.raises(ValueError, match="missing"):
        prepare(path)
    if missing != "configuration":
        if missing == "empty":
            assert services.db.path.stat().st_size == 0
        else:
            assert not services.db.path.exists()
        with pytest.raises(ValueError, match="missing"):
            Services(load_config(path))
    else:
        assert not path.exists()


def test_template_is_used_once_and_existing_settings_win(tmp_path, monkeypatch):
    template = tmp_path / "template.yaml"
    template.write_text("downloaders:\n  streamrip:\n    quality: 2\n")
    monkeypatch.setenv("CRATE_DIGGER_CONFIG_TEMPLATE", str(template))
    path = tmp_path / "config/settings.yaml"
    services = start(path)
    assert services.config.downloaders["streamrip"].quality == 2
    template.write_text("downloaders:\n  streamrip:\n    quality: 0\n")
    assert start(path).config.downloaders["streamrip"].quality == 2


def test_storage_permissions_fail_with_an_actionable_message(tmp_path, monkeypatch):
    from crate_digger.app import installation

    path = tmp_path / "settings.yaml"
    path.write_text("{}")

    def denied(*args, **kwargs):
        raise PermissionError("private filesystem detail")

    monkeypatch.setattr(installation, "NamedTemporaryFile", denied)
    with pytest.raises(ValueError, match="mounts and their permissions") as error:
        prepare(path)
    assert "private filesystem detail" not in str(error.value)


def test_deployment_secret_is_read_only_even_when_it_is_the_only_file(tmp_path):
    from crate_digger.app.connections import _secret_owner
    from crate_digger.plugins import SecretRef

    owner = _secret_owner(SecretRef(env="FIXTURE_MANAGED_SECRET", files=[Path("/run/secrets/key")]))
    assert owner == "Provided by deployment. Change this secret in the deployment settings."


@pytest.mark.parametrize("managed", [False, True])
def test_invalid_existing_or_deployment_token_is_not_replaced(tmp_path, monkeypatch, managed):
    from crate_digger.plugins import SecretRef

    path = tmp_path / "settings.yaml"
    token = Path("/run/secrets/missing-crate-digger-fixture") if managed else tmp_path / "token"
    if not managed:
        token.write_text("\n")
    path.write_text(
        yaml.safe_dump({"api": {"token": {"env": "FIXTURE_TOKEN", "files": [str(token)]}}})
    )
    monkeypatch.delenv("FIXTURE_TOKEN", raising=False)

    def no_replacement(_):
        pytest.fail("Startup must not generate a replacement for a configured token")

    monkeypatch.setattr(SecretRef, "ensure", no_replacement)
    with pytest.raises(ValueError, match="token is empty or missing"):
        prepare(path)
    assert not (tmp_path / ".local/crate_digger.db").exists()


def test_configuration_and_data_can_move_together(tmp_path, monkeypatch):
    old = tmp_path / "old"
    new = tmp_path / "new"
    monkeypatch.setenv("CRATE_DIGGER_DATA_DIR", str(old / "data"))
    services = start(old / "config/settings.yaml")
    token = InstanceKey(services.db, services.config.api.token.read()).reveal()
    old.rename(new)
    monkeypatch.setenv("CRATE_DIGGER_DATA_DIR", str(new / "data"))
    moved = start(new / "config/settings.yaml")
    assert InstanceKey(moved.db, moved.config.api.token.read()).reveal() == token
    assert moved.db.path == new / "data/crate_digger.db"
    assert not old.exists()


def test_health_check_does_not_create_a_missing_database(tmp_path, monkeypatch):
    monkeypatch.setattr("crate_digger.app.runner.Runner.wake_digs", lambda _: None)
    services = start(tmp_path / "config/settings.yaml")
    with TestClient(create_app(services), raise_server_exceptions=False) as client:
        services.db.path.unlink()
        assert client.get("/health").status_code == 500
        assert not services.db.path.exists()


def test_bundled_container_template_uses_the_configured_data_root(tmp_path, monkeypatch):
    template = Path(__file__).resolve().parents[1] / "config.example.yaml"
    data = tmp_path / "custom-data"
    monkeypatch.setenv("CRATE_DIGGER_DATA_DIR", str(data))
    monkeypatch.setenv("CRATE_DIGGER_CONFIG_TEMPLATE", str(template))
    config = prepare(tmp_path / "config/settings.yaml")
    assert config.database.path == data / "crate_digger.db"
    assert config.providers["tidal"].session_path == data / "tidal-session.json"
    assert config.api.token.files[-1] == data / "secrets/crate_digger_token"
    assert config.judge.active.api_key.files[-1] == data / "secrets/openai_api_key"
    assert config.importers["beets"].database == data / "beets/beets.db"
    assert config.acquisition.staging == data / "downloads"


def test_setup_uses_the_saved_connection_settings_without_network(tmp_path, monkeypatch):
    import httpx

    from crate_digger.integrations.rekordbox.plugin import Rekordbox

    folder = tmp_path / "collection"
    folder.mkdir()
    monkeypatch.setattr(
        Rekordbox,
        "health",
        lambda self: [] if self.config.db_dir == folder else ["Choose a folder"],
    )

    def no_network(*args, **kwargs):
        pytest.fail("Setup readiness must remain local")

    monkeypatch.setattr(httpx.Client, "send", no_network)
    services = start(tmp_path / "config/settings.yaml")
    assert services.status()["setup"]["needed"]
    services.integrations_configure("collection", "rekordbox", "db_dir", str(folder))
    assert services.status()["setup"]["needed"]
    services.integrations_configure("judge", "openai_decisions", "api_key", "fixture-key")
    assert not services.status()["setup"]["needed"]
    assert not start(services.config._path).status()["setup"]["needed"]


def test_saved_manual_preferences_do_not_restart_onboarding(tmp_path):
    services = start(tmp_path / "config/settings.yaml")
    assert services.status()["setup"]["needed"]
    services.prefs_set("Manual selector", "dj", "favourite")
    assert not services.status()["setup"]["needed"]
