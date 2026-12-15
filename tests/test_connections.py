"""Connection configuration uses isolated files and never starts discovery or assessment."""

import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
import yaml
from auth_helpers import create_owner_app as create_app
from conftest import FakeApi
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from crate_digger.app.config import load_config
from crate_digger.app.connections import BusyError
from crate_digger.app.runner import Runner
from crate_digger.app.services import Services
from crate_digger.integrations.openai_decisions.plugin import OpenAIDecisions, OpenAIDecisionsConfig
from crate_digger.integrations.rekordbox.plugin import Rekordbox
from crate_digger.integrations.soundcloud.plugin import SoundCloudConfig
from crate_digger.integrations.tidal.plugin import Tidal, TidalConfig
from crate_digger.integrations.tracklists_1001.plugin import Tracklists1001, Tracklists1001Config
from crate_digger.interfaces.cli.commands import app
from crate_digger.judging.backend import JudgeError

AUTH = {"Authorization": "Bearer fixture"}


def test_check_reads_a_database_copy_without_importing_tracks(configured, rekordbox_database):
    services, _ = configured
    services.config.collections["rekordbox"] = rekordbox_database.config
    with TestClient(create_app(services, token="fixture")) as client:
        url = "/api/integrations/collection/rekordbox/check"
        assert client.post(url).status_code == 401
        response = client.post(url, headers=AUTH)
        assert response.json()["status"] == "done"
        assert "4 tracks" in response.json()["message"]
    with services.db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM tracks").fetchone()[0] == 0
        run = services.db.runs.recent(conn)[0]
        assert run["kind"] == "integrations-check" and run["status"] == "done"
    assert rekordbox_database.opened == rekordbox_database.closed


def test_failed_checks_are_redacted_and_do_not_claim_success(configured, monkeypatch):
    services, _ = configured
    services.integrations_configure("judge", "openai_decisions", "api_key", "private-check-key")

    def fail(self):
        raise RuntimeError("Rejected private-check-key")

    monkeypatch.setattr(Rekordbox, "check", fail)
    # Listing remains local and does not test connections.
    services.integrations_list()
    run = Runner(services).run("integrations-check", {"kind": "collection", "name": "rekordbox"})
    assert run["status"] == "failed"
    assert run["result"]["status"] == "failed"
    assert "[redacted]" in run["result"]["message"]
    assert "private-check-key" not in json.dumps(run)


def test_connection_checks_respect_disabled_connections_and_their_own_lock(configured, monkeypatch):
    services, _ = configured
    services.config.collections["rekordbox"].enabled = False
    monkeypatch.setattr(Rekordbox, "check", lambda self: pytest.fail("Disabled connection checked"))
    with TestClient(create_app(services, token="fixture")) as client:
        url = "/api/integrations/collection/rekordbox/check"
        result = client.post(url, headers=AUTH).json()
        assert result["status"] == "failed" and "Enable rekordbox" in result["message"]
        services.operation_lock.acquire()
        try:
            assert client.post(url, headers=AUTH).status_code == 200
        finally:
            services.operation_lock.release()
        with services.connection_lock("rekordbox"):
            assert client.post(url, headers=AUTH).status_code == 409


@pytest.mark.parametrize("status,refuse", [(200, False), (401, False), (200, True)])
def test_judge_check_uses_one_real_request_and_rejects_refusals(status, refuse):
    api = FakeApi(status=status, refuse=refuse)
    backend = OpenAIDecisions(
        OpenAIDecisionsConfig(api_key={"env": "CRATE_DIGGER_TEST_KEY"}),
        transport=httpx.MockTransport(api),
    )
    if status == 200 and not refuse:
        assert "valid test assessment" in backend.check()
    else:
        with pytest.raises(JudgeError):
            backend.check()
    assert len(api.requests) == 1
    assert api.requests[0]["input"] == "Connection test."
    assert api.requests[0]["questions"][0]["name"] == "connection"


@pytest.mark.parametrize("valid", [True, False])
def test_tidal_check_verifies_saved_session_with_service(monkeypatch, valid):
    provider = Tidal(TidalConfig())
    monkeypatch.setattr(provider, "session", lambda: SimpleNamespace(check_login=lambda: valid))
    if valid:
        assert "connected" in provider.check()
    else:
        with pytest.raises(RuntimeError, match="Sign in again"):
            provider.check()


def test_soundcloud_settings_expose_only_account_connection_fields(configured):
    services, _ = configured
    fields = {field["key"] for field in connection(services, "soundcloud")["fields"]}
    assert fields == {"enabled"}


def test_soundcloud_settings_check_requires_account_sign_in(configured, monkeypatch):
    from crate_digger.plugins import SecretRef

    services, _ = configured
    monkeypatch.delenv("TEST_SOUNDCLOUD_ACCOUNT", raising=False)
    services.config.providers["soundcloud"] = SoundCloudConfig(
        enabled=True,
        account_token=SecretRef(env="TEST_SOUNDCLOUD_ACCOUNT"),
    )
    with TestClient(create_app(services, token="fixture")) as client:
        response = client.post("/api/integrations/provider/soundcloud/check", headers=AUTH)
    assert response.json()["status"] == "failed"
    assert "Sign in to SoundCloud" in response.json()["message"]


def test_source_check_uses_headless_browser_without_searching(monkeypatch):
    from crate_digger.integrations.tracklists_1001.extractor import (
        OneThousandOneTracklistsExtractor,
    )

    checks = []
    monkeypatch.setattr(
        OneThousandOneTracklistsExtractor,
        "check_connection",
        lambda self: checks.append(self.config),
    )
    source = Tracklists1001(Tracklists1001Config(), headed=True)
    assert "opened successfully" in source.check()
    assert checks[0].browser.headless
    assert not checks[0].pause_for_captcha
    assert checks[0].page_timeout_seconds <= 15


def test_check_is_available_in_cli(configured, monkeypatch):
    _, path = configured
    monkeypatch.setattr(Rekordbox, "check", lambda self: "Fixture database readable.")
    result = CliRunner().invoke(
        app, ["--config", str(path), "integrations", "check", "collection", "rekordbox", "--json"]
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["result"]["message"] == "Fixture database readable."


@pytest.fixture
def configured(tmp_path):
    path = tmp_path / "custom-config.yaml"
    path.write_text(
        yaml.safe_dump(
            {
                "database": {"path": str(tmp_path / "db")},
                "library": {"ignored_artists": ["Keep me"]},
                "judge": {"openai_decisions": {"model": "existing-model"}},
                "providers": {"tidal": {"queue_tracks": 23}},
            }
        )
    )
    return Services(load_config(path)), path


def connection(services, name):
    return next(row for row in services.integrations_list() if row["name"] == name)


def test_review_playlist_is_no_longer_available(configured):
    services, path = configured
    tidal = connection(services, "tidal")
    assert "playlist" not in tidal["capabilities"]
    assert "playlist_name" not in {field["key"] for field in tidal["fields"]}
    with TestClient(create_app(services, token="fixture")) as client:
        response = client.post("/api/runs", headers=AUTH, json={"kind": "playlist-sync"})
        assert response.status_code == 422
    with services.db.connect() as conn:
        assert not services.db.runs.recent(conn)
    result = CliRunner().invoke(app, ["--config", str(path), "playlist", "sync"])
    assert result.exit_code == 2
    assert "No such command" in result.output


def test_configuration_persists_to_loaded_file_and_preserves_other_settings(configured):
    services, path = configured
    services.integrations_configure("collection", "rekordbox", "db_dir", "/new/rekordbox")
    services.integrations_configure("collection", "rekordbox", "enabled", True)
    services.integrations_configure("judge", "openai_decisions", "max_concurrency", 3)
    reloaded = load_config(path)
    assert reloaded.collections["rekordbox"].db_dir == Path("/new/rekordbox")
    assert reloaded.collections["rekordbox"].enabled
    assert reloaded.judge.active.max_concurrency == 3
    assert reloaded.judge.active.model == "existing-model"
    assert reloaded.providers["tidal"].queue_tracks == 23
    assert reloaded.library.ignored_artists == ["Keep me"]
    assert not Path("config.yaml").exists()
    with services.db.connect() as conn:
        assert not services.db.runs.recent(conn)
        assert services.db.settings.taste(conn).judge_enabled is None


@pytest.mark.parametrize(
    "kind,name,field,value",
    [
        ("collection", "rekordbox", "mode", "auto"),
        ("collection", "rekordbox", "xml_path", "/export.xml"),
        ("collection", "rekordbox", "library.root", "/music"),
        ("collection", "files", "enabled", True),
        ("judge", "openai_decisions", "base_url", "https://attacker.example/v1"),
        ("judge", "openai_decisions", "max_concurrency", 0),
        ("source", "1001tracklists", "browser.headless", False),
        ("provider", "tidal", "session_path", "/do/not/change"),
        ("provider", "unknown", "enabled", True),
        ("provider", "tidal", "queue_tracks", -1),
        ("provider", "tidal", "queue_tracks", 25),
        ("provider", "soundcloud", "queue_tracks", 25),
        ("provider", "beatport", "queue_tracks", 25),
        ("provider", "soundcloud", "fallback_only", False),
        ("provider", "beatport", "fallback_only", False),
        ("provider", "tidal", "playlist_name", "  "),
        ("source", "1001tracklists", "max_tracklists_per_search", 0),
    ],
)
def test_invalid_or_unexposed_settings_leave_file_and_runtime_unchanged(
    configured, kind, name, field, value
):
    services, path = configured
    before = path.read_bytes(), services.config.model_dump()
    with pytest.raises(ValueError):
        services.integrations_configure(kind, name, field, value)
    assert (path.read_bytes(), services.config.model_dump()) == before


def test_only_rekordbox_database_settings_are_exposed(configured):
    services, _ = configured
    collections = [row for row in services.integrations_list() if row["kind"] == "collection"]
    assert [row["name"] for row in collections] == ["rekordbox"]
    assert [field["key"] for field in collections[0]["fields"]] == [
        "enabled",
        "db_dir",
    ]


def test_null_sections_and_home_paths_are_supported(configured):
    services, path = configured
    raw = yaml.safe_load(path.read_text())
    raw["collections"] = {"rekordbox": None}
    path.write_text(yaml.safe_dump(raw))
    services.integrations_configure("collection", "rekordbox", "enabled", True)
    services.integrations_configure("collection", "rekordbox", "db_dir", "~/Fixture/rekordbox")
    assert load_config(path).collections["rekordbox"].enabled
    assert services.config.collections["rekordbox"].db_dir == Path.home() / "Fixture/rekordbox"


def test_secret_is_private_write_only_replaceable_and_redacted(configured):
    services, path = configured
    original = path.read_bytes()
    key = "fixture-private-api-key"
    result = services.integrations_configure("judge", "openai_decisions", "api_key", key)
    secret_path = services.config.judge.active.api_key.files[-1]
    assert secret_path.read_text().strip() == key
    assert secret_path.stat().st_mode & 0o777 == 0o600
    assert path.read_bytes() == original
    assert key not in json.dumps(result)
    assert services.db.runs.redactor.text(key) == "[redacted]"
    password = next(field for field in result["fields"] if field["key"] == "api_key")
    assert password["configured"] and password["value"] == ""
    services.integrations_configure("judge", "openai_decisions", "api_key", "replacement-key")
    assert secret_path.read_text().strip() == "replacement-key"
    assert load_config(path).judge.active.api_key.read() == "replacement-key"


@pytest.mark.parametrize("managed_by", ["environment", "mounted_file"])
def test_managed_secrets_explain_why_they_are_read_only(configured, monkeypatch, managed_by):
    services, _ = configured
    ref = services.config.judge.active.api_key
    if managed_by == "environment":
        monkeypatch.setenv(ref.env, "managed-key")
    else:
        mounted = Path("mounted-secret")
        mounted.write_text("managed-key")
        ref.files = [mounted, ref.files[-1]]
    password = next(
        field
        for field in connection(services, "openai_decisions")["fields"]
        if field["key"] == "api_key"
    )
    assert password["readonly"] and "Managed by" in password["help"]
    with pytest.raises(ValueError, match="Managed by"):
        services.integrations_configure("judge", "openai_decisions", "api_key", "new-key")
    assert not ref.files[-1].exists()


def test_failed_file_write_keeps_active_configuration(configured, monkeypatch):
    services, path = configured
    original = path.read_bytes()

    def fail(*args):
        raise PermissionError("read-only mount")

    monkeypatch.setattr("crate_digger.app.connections._atomic_write", fail)
    with pytest.raises(ValueError, match="permissions"):
        services.integrations_configure("provider", "tidal", "enabled", False)
    assert services.config.providers["tidal"].enabled
    assert services.config.providers["tidal"].queue_tracks == 23
    assert path.read_bytes() == original


def test_configuration_and_runs_share_one_operation_lock(configured):
    services, _ = configured
    runner = Runner(services)
    services.operation_lock.acquire()
    try:
        with pytest.raises(BusyError):
            services.integrations_configure("collection", "rekordbox", "enabled", True)
        with pytest.raises(BusyError):
            runner.submit("collection-sync", {})
    finally:
        services.operation_lock.release()


def test_api_auth_validation_and_busy_state(configured):
    services, _ = configured
    url = "/api/integrations/provider/tidal"
    body = {"field": "enabled", "value": False}
    with TestClient(create_app(services, token="fixture")) as client:
        assert client.patch(url, json=body).status_code == 401
        result = client.patch(url, headers=AUTH, json=body)
        assert result.status_code == 200
        assert not services.config.providers["tidal"].enabled
        assert (
            client.patch(
                url, headers=AUTH, json={"field": "session_path", "value": "bad"}
            ).status_code
            == 422
        )
        services.operation_lock.acquire()
        try:
            assert client.patch(url, headers=AUTH, json=body).status_code == 409
        finally:
            services.operation_lock.release()


def test_cli_configures_loaded_file_and_reads_key_from_stdin(configured):
    _, path = configured
    runner = CliRunner()
    result = runner.invoke(
        app,
        [
            "--config",
            str(path),
            "integrations",
            "configure",
            "collection",
            "rekordbox",
            "enabled",
            "true",
            "--json",
        ],
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["enabled"]
    result = runner.invoke(
        app,
        [
            "--config",
            str(path),
            "integrations",
            "configure",
            "judge",
            "openai_decisions",
            "api_key",
            "-",
            "--json",
        ],
        input="fixture-stdin-key\n",
    )
    assert result.exit_code == 0, result.output
    assert "fixture-stdin-key" not in result.output
    assert load_config(path).judge.active.api_key.read() == "fixture-stdin-key"


def test_folder_browser_is_authenticated_read_only_and_lists_only_directories(configured, tmp_path):
    from auth_helpers import ORIGIN, login_owner

    services, config_path = configured
    root = tmp_path / "folders"
    root.mkdir()
    for name in ("zeta", "Alpha", ".hidden"):
        (root / name).mkdir()
    (root / "master.db").write_text("private database contents")
    services.config.collections["rekordbox"].db_dir = root
    before = config_path.read_bytes()
    url = "/api/integrations/collection/rekordbox/folders"
    with TestClient(create_app(services, token="fixture"), base_url=ORIGIN) as client:
        assert client.get(url, params={"field": "db_dir"}).status_code == 401
        # Instance API key alone cannot browse server directories or mutate server paths.
        assert client.get(url, params={"field": "db_dir"}, headers=AUTH).status_code == 401
        assert (
            client.patch(
                "/api/integrations/collection/rekordbox",
                headers=AUTH,
                json={"field": "db_dir", "value": str(root)},
            ).status_code
            == 401
        )
        owner_headers = login_owner(client)
        response = client.get(url, params={"field": "db_dir"})
        assert response.status_code == 200
        data = response.json()
        assert data["path"] == str(root.resolve())
        assert [entry["name"] for entry in data["directories"]] == ["Alpha", "zeta"]
        assert data["parent"] == str(root.parent.resolve())
        assert data["breadcrumbs"][-1] == {"name": "folders", "path": str(root.resolve())}
        assert "private database contents" not in response.text
        assert client.get(url, params={"field": "enabled"}).status_code == 422
        assert client.get(url, params={"field": "copy_dir"}).status_code == 422
        result = client.get(url, params={"field": "db_dir", "path": str(root / "master.db")})
        assert result.status_code == 422 and "Folder not found" in result.json()["detail"]
        assert (
            client.patch(
                "/api/integrations/collection/rekordbox",
                headers=owner_headers,
                json={"field": "db_dir", "value": str(root)},
            ).status_code
            == 200
        )
    assert (
        config_path.read_bytes() == before
        or services.config.collections["rekordbox"].db_dir == root
    )
    assert services.config.collections["rekordbox"].db_dir == root


def test_openai_decisions_client_disables_redirects_and_env_proxies():
    backend = OpenAIDecisions(OpenAIDecisionsConfig(api_key={"env": "CRATE_DIGGER_TEST_KEY"}))
    with backend.session() as client:
        assert client.follow_redirects is False
        assert client._trust_env is False


def test_mcp_integrations_configure_rejects_server_paths_and_base_url(configured):
    import asyncio

    from mcp.server.mcpserver.exceptions import ToolError

    from crate_digger.interfaces.mcp.server import create_mcp

    services, _ = configured
    server = create_mcp(services, Runner(services))
    for kind, name, field, value in [
        ("collection", "rekordbox", "db_dir", "/tmp"),
        ("judge", "openai_decisions", "base_url", "https://attacker.example/v1"),
    ]:
        with pytest.raises(ToolError):
            asyncio.run(
                server.call_tool(
                    "integrations_configure",
                    {"kind": kind, "name": name, "field": field, "value": value},
                )
            )


def test_folder_browser_opens_nearest_existing_parent_and_reports_permissions(
    configured, tmp_path, monkeypatch
):
    services, _ = configured
    services.config.collections["rekordbox"].db_dir = tmp_path / "missing" / "library"
    result = services.integrations_folders("collection", "rekordbox", "db_dir")
    assert result["path"] == str(tmp_path.resolve())
    with pytest.raises(ValueError, match="Folder not found"):
        services.integrations_folders(
            "collection", "rekordbox", "db_dir", str(tmp_path / "missing")
        )
    original = Path.iterdir

    def denied(self):
        if self == tmp_path.resolve():
            raise PermissionError("private system detail")
        return original(self)

    monkeypatch.setattr(Path, "iterdir", denied)
    with pytest.raises(ValueError, match="Permission denied") as error:
        services.integrations_folders("collection", "rekordbox", "db_dir", str(tmp_path))
    assert "private system detail" not in str(error.value)


def test_downloads_toggle_enables_internal_components_atomically(tmp_path):
    from crate_digger.app import connections
    from crate_digger.app.config import AppConfig

    path = tmp_path / "config.yaml"
    raw = {
        "acquisition": {"enabled": False, "exclusive_imports": True},
        "downloaders": {"streamrip": {"enabled": False, "quality": 3}},
        "importers": {
            "beets": {
                "enabled": False,
                "library": str(tmp_path / "music"),
                "database": str(tmp_path / "custom.db"),
            }
        },
    }
    path.write_text(yaml.safe_dump(raw))
    config = AppConfig.model_validate(raw)
    config._path = path
    enabled = connections.configure(config, "downloader", "streamrip", "acquisition.enabled", True)
    assert enabled.acquisition.enabled
    assert enabled.downloaders["streamrip"].enabled
    assert enabled.importers["beets"].enabled
    assert enabled.downloaders["streamrip"].quality == 3
    assert enabled.importers["beets"].library == tmp_path / "music"
    assert enabled.importers["beets"].database == tmp_path / "custom.db"
    disabled = connections.configure(
        enabled, "downloader", "streamrip", "acquisition.enabled", False
    )
    assert not disabled.acquisition.enabled
    assert disabled.downloaders["streamrip"].enabled
    assert disabled.importers["beets"].enabled
    assert disabled.acquisition.exclusive_imports


def test_download_connection_fields_hide_internal_details(tmp_path):
    from crate_digger.app.config import AppConfig
    from crate_digger.app.services import Services

    services = Services(AppConfig(database={"path": tmp_path / "db"}))
    rows = services.integrations_list()
    downloader = next(r for r in rows if r["kind"] == "downloader")
    importer = next(r for r in rows if r["kind"] == "importer")
    assert {f["key"] for f in downloader["fields"]} == {"acquisition.enabled", "quality"}
    assert {f["key"] for f in importer["fields"]} == {"library"}
    quality = next(f for f in downloader["fields"] if f["key"] == "quality")
    assert quality["type"] == "choice"
    assert quality["options"] == [
        [0, "256kbps AAC"],
        [1, "320kbps AAC"],
        [2, "16/44.1 FLAC"],
        [3, "24/44.1 FLAC"],
    ]
    assert importer["fields"][0]["label"] == "Download location"
    assert importer["fields"][0]["directory"]


def test_download_settings_can_change_while_a_dig_holds_operation_lock(
    configured, tmp_path, monkeypatch
):
    from auth_helpers import ORIGIN, login_owner

    services, path = configured
    with TestClient(create_app(services, token="fixture"), base_url=ORIGIN) as client:
        owner_headers = login_owner(client)
        worker = services.download_coordinator
        starts = []

        def start():
            starts.append(True)
            assert services.config.acquisition.enabled
            assert services.config.downloaders["streamrip"].enabled
            assert services.config.importers["beets"].enabled
            worker.started = True

        monkeypatch.setattr(worker, "start", start)
        with services.operation_lock:
            for kind, name, field, value in [
                ("downloader", "streamrip", "acquisition.enabled", True),
                ("downloader", "streamrip", "quality", 2),
                ("importer", "beets", "library", str(tmp_path / "downloads")),
                ("downloader", "streamrip", "acquisition.enabled", False),
                ("downloader", "streamrip", "acquisition.enabled", True),
            ]:
                response = client.patch(
                    f"/api/integrations/{kind}/{name}",
                    headers=owner_headers if field == "library" else AUTH,
                    json={"field": field, "value": value},
                )
                assert response.status_code == 200, response.text
                assert services.operation_lock.locked()
            assert (
                client.patch(
                    "/api/integrations/provider/tidal",
                    headers=AUTH,
                    json={"field": "enabled", "value": False},
                ).status_code
                == 409
            )
        assert starts == [True]
    saved = load_config(path)
    assert saved.acquisition.enabled
    assert saved.downloaders["streamrip"].quality == 2
    assert saved.importers["beets"].library == tmp_path / "downloads"
    assert saved.providers["tidal"].queue_tracks == 23


def test_concurrent_download_settings_preserve_both_edits(configured, monkeypatch, tmp_path):
    import threading
    from concurrent.futures import ThreadPoolExecutor

    from crate_digger.app import connections

    services, path = configured
    first_entered = threading.Event()
    release = threading.Event()
    second_started = threading.Event()
    second_entered = threading.Event()
    original = connections.configure

    def configure(config, kind, name, field, value):
        if field == "quality":
            first_entered.set()
            assert release.wait(5)
        else:
            second_entered.set()
        return original(config, kind, name, field, value)

    def save_location():
        second_started.set()
        return services.integrations_configure(
            "importer", "beets", "library", str(tmp_path / "downloads")
        )

    monkeypatch.setattr(connections, "configure", configure)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(
            services.integrations_configure, "downloader", "streamrip", "quality", 3
        )
        try:
            assert first_entered.wait(5)
            second = pool.submit(save_location)
            assert second_started.wait(5)
            assert not second_entered.wait(0.1)
        finally:
            release.set()
        first.result(timeout=5)
        second.result(timeout=5)
    saved = load_config(path)
    assert (
        saved.downloaders["streamrip"].quality
        == services.config.downloaders["streamrip"].quality
        == 3
    )
    assert (
        saved.importers["beets"].library
        == services.config.importers["beets"].library
        == tmp_path / "downloads"
    )
