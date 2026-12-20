"""Acquisition safety and recovery on isolated databases and generated audio."""

import asyncio
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import pytest
from auth_helpers import create_owner_app as create_app
from conftest import add_set, track_id
from fastapi.testclient import TestClient

from crate_digger.acquisition import audio
from crate_digger.acquisition.service import DownloadConflict
from crate_digger.acquisition.worker import Coordinator, Interrupted
from crate_digger.app.config import AppConfig
from crate_digger.app.services import Services
from crate_digger.db import downloads
from crate_digger.integrations.streamrip.plugin import Streamrip
from crate_digger.integrations.tidal.plugin import Tidal
from crate_digger.interfaces.api.downloads import events

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / ".local/acquisition-runtime/bin/python"


@pytest.fixture
def acquisition(tmp_path, monkeypatch):
    music = tmp_path / "music"
    music.mkdir()
    config = tmp_path / "beets.yaml"
    config.write_text("paths:\n  singleton: $artist - $title\n")
    settings = AppConfig.model_validate(
        {
            "database": {"path": str(tmp_path / "app.db")},
            "acquisition": {
                "enabled": True,
                "exclusive_imports": True,
                "staging": str(tmp_path / "stage"),
            },
            "downloaders": {"streamrip": {"enabled": True, "python": sys.executable}},
            "importers": {
                "beets": {
                    "enabled": True,
                    "python": str(RUNTIME),
                    "config_path": str(config),
                    "database": str(tmp_path / "beets.db"),
                    "library": str(music),
                }
            },
        }
    )
    services = Services(settings)
    monkeypatch.setattr(Streamrip, "health", lambda _: [])
    monkeypatch.setattr(Tidal, "health", lambda _: [])
    monkeypatch.setattr(
        Tidal,
        "download_session",
        lambda _: {"access_token": "fixture-access", "user_id": "42"},
    )
    add_set(services.db, "https://fixture/set", ["Selector"], ["Maker - Song", "Maker - Other"])
    ids = [track_id(services.db, name) for name in ("Maker - Song", "Maker - Other")]
    with services.db.connect() as conn:
        for index, tid in enumerate(ids):
            services.db.links.set(
                conn, tid, "tidal", str(100 + index), "https://tidal.com/track/100", 100
            )
            services.db.reviews.set(conn, tid, "up")
    worker = Coordinator(services)
    worker.started = True
    services.download_coordinator = worker
    return services, worker, ids


def enqueue(services, tid, key="request", again=False):
    return services.downloads_add([tid], key, again)["items"][0]["job"]


def test_duplicate_race_and_idempotency(acquisition):
    services, _, ids = acquisition
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = list(pool.map(lambda key: enqueue(services, ids[0], key), ["one", "two"]))
    assert jobs[0]["id"] == jobs[1]["id"]
    assert enqueue(services, ids[0], "one")["id"] == jobs[0]["id"]
    with pytest.raises(DownloadConflict):
        services.downloads_add([ids[1]], "one")
    with services.db.read() as conn:
        assert conn.execute("SELECT COUNT(*) FROM download_jobs").fetchone()[0] == 1
        snapshot = downloads.snapshot(conn)
        assert snapshot["jobs"][0]["artist"] == "Maker"


def test_completion_history_and_again_do_not_change_review_or_ownership(acquisition):
    services, worker, ids = acquisition
    job = enqueue(services, ids[0])
    worker.update(job["id"], status="succeeded")
    services.tracks_review(ids[0], "down")
    assert enqueue(services, ids[0], "normal")["id"] == job["id"]
    repeated = enqueue(services, ids[0], "again", True)
    assert repeated["id"] != job["id"]
    assert enqueue(services, ids[0], "again-active", True)["id"] == repeated["id"]
    with services.db.read() as conn:
        assert conn.execute("SELECT owned FROM tracks WHERE id=?", (ids[0],)).fetchone()[0] == 0
        assert (
            conn.execute("SELECT verdict FROM reviews WHERE track_id=?", (ids[0],)).fetchone()[0]
            == "down"
        )


def test_successful_download_leaves_queue_before_pagination(acquisition):
    services, worker, ids = acquisition
    first = services.downloads_list(limit=1)["items"][0]["track_id"]
    remaining = next(tid for tid in ids if tid != first)
    job = enqueue(services, first)
    assert services.downloads_list(limit=1)["total"] == 2
    worker.update(job["id"], status="failed")
    assert services.downloads_list(limit=1)["total"] == 2
    worker.update(job["id"], status="succeeded")
    page = services.downloads_list(limit=1)
    assert page["total"] == 1
    assert [row["track_id"] for row in page["items"]] == [remaining]
    assert services.downloads_list(offset=1)["items"] == []
    assert services.downloads_list("history")["items"][0]["id"] == job["id"]
    with services.db.connect() as conn:
        conn.execute(
            "UPDATE track_links SET external_id=? WHERE track_id=?", (job["external_id"], remaining)
        )
    assert services.downloads_list()["total"] == 0


def test_missing_match_and_ownership_are_explicit(acquisition):
    services, _, ids = acquisition
    with services.db.connect() as conn:
        conn.execute("DELETE FROM track_links WHERE track_id=?", (ids[0],))
        conn.execute("UPDATE tracks SET owned=1 WHERE id=?", (ids[1],))
    result = services.downloads_add(ids, "batch")["items"]
    assert "No saved match" in result[0]["reason"]
    assert "Already owned" in result[1]["reason"]
    assert len(services.downloads_list()["items"]) == 1


def test_retry_and_cancel_request_keys_are_idempotent(acquisition):
    services, worker, ids = acquisition
    job = enqueue(services, ids[0])
    cancelled = services.downloads_cancel(job["id"], "cancel")
    assert cancelled["status"] == "cancelled"
    assert services.downloads_cancel(job["id"], "cancel") == cancelled
    retried = services.downloads_retry(job["id"], "retry")
    assert retried["status"] == "queued"
    assert services.downloads_retry(job["id"], "retry") == retried
    with pytest.raises(DownloadConflict):
        services.downloads_cancel(job["id"], "retry")


def test_replay_reset_and_atomic_trace_state(acquisition):
    services, worker, ids = acquisition
    job = enqueue(services, ids[0])
    with services.db.read() as conn:
        cursor = downloads.snapshot(conn)["cursor"]
    worker.stage(job["id"], "download")
    worker.finished(job["id"], "download", {"duration": 3})
    with services.db.read() as conn:
        replay = downloads.replay(conn, cursor)
        assert len(replay) == 2
        assert replay[-1]["job"]["detail"]["stages"]["download"]["status"] == "done"
        assert downloads.replay(conn, "wrong:2") is None
        assert downloads.replay(conn, cursor.split(":")[0] + ":999999") is None
    with services.db.connect() as conn:
        conn.execute(
            "DELETE FROM download_events WHERE sequence < (SELECT MAX(sequence) FROM download_events)"
        )
    with services.db.read() as conn:
        assert downloads.replay(conn, cursor) is None


def test_stream_snapshot_then_committed_update_without_lost_wakeup(acquisition):
    services, worker, ids = acquisition
    job = enqueue(services, ids[0])

    async def scenario():
        request = SimpleNamespace(is_disconnected=lambda: asyncio.sleep(0, result=False))
        stream = events(services, worker, request, "")
        first = await anext(stream)
        assert "event: snapshot" in first
        worker.stage(job["id"], "download")
        second = await anext(stream)
        assert "event: progress" in second
        assert '"running"' in second
        await stream.aclose()

    asyncio.run(scenario())


def test_disabled_api_reads_are_authenticated_and_stream_closes(tmp_path):
    services = Services(AppConfig.model_validate({"database": {"path": str(tmp_path / "db")}}))
    with TestClient(create_app(services, token="secret")) as client:
        assert client.get("/api/downloads").status_code == 401
        response = client.get("/api/downloads/events", headers={"Authorization": "Bearer secret"})
        assert response.status_code == 200
        assert '"enabled": false' in response.text
        assert (
            client.post(
                "/api/downloads",
                headers={"Authorization": "Bearer secret"},
                json={"track_ids": [1], "request_key": "x"},
            ).status_code
            == 409
        )


@pytest.fixture
def fixture_audio(tmp_path):
    path = tmp_path / "source.flac"
    subprocess.run(
        [
            shutil.which("ffmpeg"),
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=3",
            "-metadata",
            "artist=Maker",
            "-metadata",
            "title=Song",
            "-metadata",
            "date=2026",
            "-metadata",
            "genre=Wrong provider genre",
            str(path),
        ],
        check=True,
    )
    return path


def beets_request(services, source, job_id, journal):
    cfg = services.config.importers["beets"]
    return {
        "config": str(cfg.config_path),
        "database": str(cfg.database),
        "library": str(cfg.library),
        "source": str(source),
        "journal": str(journal),
        "job_id": job_id,
        "external_id": "100",
        "genre": {"id": 9, "label": "UK Garage", "basis": "override"},
    }


def invoke_beets(request):
    assert RUNTIME.is_file(), (
        "Install requirements-acquisition.txt in .local/acquisition-runtime first"
    )
    result = subprocess.run(
        [str(RUNTIME), str(ROOT / "crate_digger/integrations/beets/bridge.py")],
        input=json.dumps(request),
        text=True,
        capture_output=True,
        check=True,
    )
    return json.loads(result.stdout)["result"]


def test_real_beets_retry_repeat_and_authoritative_genre(acquisition, fixture_audio, tmp_path):
    services, _, _ = acquisition
    request = beets_request(services, fixture_audio, "one", tmp_path / "one.json")
    first = invoke_beets(request)
    repeated = invoke_beets(request)
    assert first["beets_item_id"] == repeated["beets_item_id"]
    assert fixture_audio.is_file()
    second = invoke_beets(request | {"job_id": "two", "journal": str(tmp_path / "two.json")})
    assert second["path"] != first["path"]
    assert Path(first["path"]).is_file()
    code = "from mediafile import MediaFile; import json,sys; m=MediaFile(sys.argv[1]); print(json.dumps([m.genres,m.comments]))"
    tags = json.loads(subprocess.check_output([str(RUNTIME), "-c", code, first["path"]], text=True))
    assert tags == [["UK Garage"], "2026 / UK Garage"]
    with sqlite3.connect(request["database"]) as conn:
        assert conn.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 2
    audio.verify(Path(first["path"]), 3, Path(request["library"]))


def test_beets_no_genre_does_not_retain_provider_classification(
    acquisition, fixture_audio, tmp_path
):
    services, _, _ = acquisition
    request = beets_request(services, fixture_audio, "blank", tmp_path / "blank.json") | {
        "genre": None
    }
    receipt = invoke_beets(request)
    code = "from mediafile import MediaFile; import json,sys; m=MediaFile(sys.argv[1]); print(json.dumps([m.genres,m.comments]))"
    tags = json.loads(
        subprocess.check_output([str(RUNTIME), "-c", code, receipt["path"]], text=True)
    )
    assert not tags[0] and not tags[1]


def test_verification_rejects_wrong_duration_and_outside_paths(fixture_audio, tmp_path):
    with pytest.raises(ValueError, match="duration"):
        audio.verify(fixture_audio, 300, tmp_path)
    with pytest.raises(ValueError, match="outside"):
        audio.verify(fixture_audio, 3, tmp_path / "other")


def test_worker_resumes_finished_transfer_and_reconciles_import(
    acquisition, fixture_audio, tmp_path, monkeypatch
):
    services, worker, ids = acquisition
    job = enqueue(services, ids[0])
    root = services.config.acquisition.staging / job["id"]
    root.mkdir(parents=True)
    source = root / "track.flac"
    shutil.copyfile(fixture_audio, source)
    (root / "manifest.json").write_text(
        json.dumps({"path": str(source), "duration": 3, "provider": "tidal", "external_id": "100"})
    )
    # Simulate Beets completing before Crate Digger commits the import receipt.
    imported = invoke_beets(
        beets_request(services, source, job["id"], root / "import.json") | {"genre": None}
    )
    worker.execute(job["id"])
    completed = services.downloads_show(job["id"])
    assert completed["status"] == "succeeded", completed
    assert completed["detail"]["import"]["beets_item_id"] == imported["beets_item_id"]
    with sqlite3.connect(services.config.importers["beets"].database) as conn:
        assert conn.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 1
    Path(imported["path"]).unlink()
    assert services.downloads_show(job["id"])["status"] == "succeeded"


def test_cancelled_child_is_reaped(acquisition, monkeypatch):
    services, worker, ids = acquisition
    job = enqueue(services, ids[0])
    services.downloads_cancel(job["id"], "cancel")
    with pytest.raises(Interrupted):
        worker.child(job["id"], [sys.executable, "-c", "import time; time.sleep(60)"])


@pytest.mark.parametrize("boundary", ["before_copy", "after_copy"])
def test_beets_recovers_pre_copy_and_post_copy_crashes(
    acquisition, fixture_audio, tmp_path, boundary
):
    services, _, _ = acquisition
    request = beets_request(services, fixture_audio, boundary, tmp_path / "crash.json")
    bridge = ROOT / "crate_digger/integrations/beets/bridge.py"
    if boundary == "before_copy":
        injection = "import shutil; shutil.copyfile=lambda *a,**kw: (_ for _ in ()).throw(RuntimeError('crash'))"
    else:
        injection = """import os
original = os.replace
def replace(source, destination):
    original(source, destination)
    if str(destination).endswith('.flac'):
        raise RuntimeError('crash')
os.replace = replace"""
    code = (
        f"import runpy,json,sys; m=runpy.run_path({str(bridge)!r}); "
        + injection
        + "\nm['run'](json.load(sys.stdin))"
    )
    crashed = subprocess.run(
        [str(RUNTIME), "-c", code], input=json.dumps(request), text=True, capture_output=True
    )
    assert crashed.returncode != 0
    assert Path(request["journal"]).is_file()
    result = invoke_beets(request)
    assert Path(result["path"]).is_file()
    with sqlite3.connect(request["database"]) as conn:
        assert conn.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 1


def test_only_one_coordinator_can_own_database(acquisition, monkeypatch):
    services, worker, _ = acquisition
    monkeypatch.setattr(worker, "drain", lambda: worker.stop_event.wait())
    worker.start()
    other = Coordinator(services)
    try:
        with pytest.raises(RuntimeError, match="Another download coordinator"):
            other.start()
    finally:
        worker.close()


def test_pinned_streamrip_artwork_api_supports_patched_pillow(tmp_path):
    code = """from PIL import Image
from streamrip.media.artwork import downscale_image
from streamrip.client.tidal import TidalClient
from streamrip.config import Config
import pathlib, sys
path = pathlib.Path(sys.argv[1])
Image.new('RGB', (100, 50)).save(path)
downscale_image(str(path), 20)
assert Image.open(path).size == (20, 10)
"""
    subprocess.run([str(RUNTIME), "-c", code, str(tmp_path / "cover.jpg")], check=True)


@pytest.mark.parametrize("rejected", [False, True])
def test_streamrip_uses_provider_access_without_refresh_or_private_config(tmp_path, rejected):
    code = """import asyncio, runpy, sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from aiohttp import ClientResponseError
from streamrip.client.tidal import TidalClient
from streamrip.db import Database, Dummy
from streamrip.media.track import PendingSingle
bridge = runpy.run_path(sys.argv[1])
async def check_catalogue(client, config):
    # Streamrip's parser recognises HI_RES, while Tidal sends HI_RES_LOSSLESS.
    item = dict(id=100, duration=210, title="Song", album=dict(title="Release"),
                artists=[dict(name="Maker")], allowStreaming=True, isrc=None, copyright=None,
                audioQuality="HI_RES_LOSSLESS")
    config.session.downloads.folder = "."
    config.session.filepaths.add_singles_to_folder = False
    client.get_downloadable = AsyncMock()
    with patch.object(TidalClient, '_api_request', return_value=item) as lookup:
        track = await PendingSingle("100", client, config, Database(Dummy(), Dummy())).resolve()
        lookup.assert_awaited_once_with("tracks/100")
        assert track.meta.info.quality == 3
        assert client.duration == 210
        client.get_downloadable.assert_awaited_once_with("100", 2)
    for change, expected in [({"id":101}, "identity"), ({"duration":"nan"}, "identity"),
                             ({"allowStreaming":False}, "unavailable")]:
        with patch.object(TidalClient, '_api_request', return_value=item | change):
            try:
                await client.get_metadata("100", "track")
            except bridge['DownloadFailure'] as error:
                assert str(error) == expected
            else:
                raise AssertionError("Invalid provider response accepted")
    with patch('asyncio.sleep', new_callable=AsyncMock):
        read = bridge['provider_read']
        assert await read(AsyncMock(side_effect=[TimeoutError(), item])) == item
        for status, code, attempts in [(503,"connection",2),(429,"rate_limit",1),(401,"auth",1)]:
            fetch = AsyncMock(side_effect=ClientResponseError(None, (), status=status))
            try:
                await read(fetch)
            except bridge['DownloadFailure'] as error:
                assert str(error) == code and fetch.await_count == attempts
            else:
                raise AssertionError("Provider failure not surfaced")
async def probe():
    session = SimpleNamespace(close=AsyncMock())
    authenticate = AsyncMock(side_effect=ValueError('denied') if sys.argv[2] == 'True' else None)
    with patch.object(TidalClient, 'get_session', AsyncMock(return_value=session)), \
         patch.object(TidalClient, '_login_by_access_token', authenticate), \
         patch.object(TidalClient, 'login', side_effect=AssertionError('Separate login forbidden')), \
         patch.object(TidalClient, '_refresh_access_token', side_effect=AssertionError('Wrong OAuth client')):
        if sys.argv[2] == 'True':
            try:
                await bridge['connected_client'](2, {'access_token':'fixture', 'user_id':'42'})
            except ValueError as error:
                assert str(error) == 'auth'
            else:
                raise AssertionError('Rejected credentials must block')
            session.close.assert_awaited_once()
        else:
            config, client = await bridge['connected_client'](2, {'access_token':'fixture', 'user_id':'42'})
            assert client.logged_in
            assert config.session.tidal.quality == 2
            assert not config.session.tidal.refresh_token
            await check_catalogue(client, config)
            await client.session.close()
        authenticate.assert_awaited_once_with('fixture', '42')
asyncio.run(probe())
"""
    subprocess.run(
        [
            str(RUNTIME),
            "-c",
            code,
            str(ROOT / "crate_digger/integrations/streamrip/bridge.py"),
            str(rejected),
        ],
        cwd=tmp_path,
        check=True,
    )
    assert list(tmp_path.iterdir()) == []


def test_aac_verification_rejects_truncation(tmp_path):
    source = tmp_path / "track.m4a"
    subprocess.run(
        [
            shutil.which("ffmpeg"),
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=3",
            "-c:a",
            "aac",
            str(source),
        ],
        check=True,
    )
    assert audio.verify(source, 3, tmp_path)["codec_name"] == "aac"
    source.write_bytes(source.read_bytes()[:100])
    with pytest.raises(ValueError, match="verification"):
        audio.verify(source, 3, tmp_path)


def test_progress_secrets_are_redacted_before_persistence(acquisition):
    services, worker, ids = acquisition
    job = enqueue(services, ids[0])
    worker.update(
        job["id"],
        detail={"transfer": {"bytes": 10, "access_token": "private-token"}},
        error="Authorization: Bearer private-token",
    )
    with services.db.read() as conn:
        stored = conn.execute(
            "SELECT detail,error FROM download_jobs WHERE id=?", (job["id"],)
        ).fetchone()
        events = [r[0] for r in conn.execute("SELECT payload FROM download_events")]
    assert "private-token" not in json.dumps([tuple(stored), events])
    assert "[redacted]" in stored["detail"]


def test_child_failure_allows_only_known_diagnostics(acquisition, monkeypatch):
    services, worker, ids = acquisition
    for tid, code in zip(ids, ("rate_limit", "untrusted-secret"), strict=True):
        job = enqueue(services, tid, str(tid))
        line = json.dumps({"failure": code, "error": "untrusted-secret"})
        monkeypatch.setattr(
            Streamrip, "command", lambda _, line=line: [sys.executable, "-c", f"print({line!r})"]
        )
        worker.execute(job["id"])
        saved = services.downloads_show(job["id"])
        assert saved["status"] == "failed"
        assert ("limiting requests" in saved["error"]) == (code == "rate_limit")
        assert "untrusted-secret" not in json.dumps(saved)


def test_replayed_request_survives_disabled_downloader(acquisition):
    services, worker, ids = acquisition
    original = services.downloads_add([ids[0]], "stable")
    services.config.acquisition.enabled = False
    worker.started = False
    assert services.downloads_add([ids[0]], "stable") == original


def test_beets_uses_own_default_naming_without_external_config(
    acquisition, fixture_audio, tmp_path
):
    services, _, _ = acquisition
    request = beets_request(services, fixture_audio, "own-defaults", tmp_path / "default.json")
    request["config"] = str(tmp_path / "not-present.yaml")
    result = invoke_beets(request)
    assert Path(result["path"]).name == "Maker - Song.flac"


def test_running_child_is_terminated_and_reaped_on_cancel(acquisition, tmp_path):
    services, worker, ids = acquisition
    job = enqueue(services, ids[0])
    worker.update(job["id"], status="running")
    pidfile = tmp_path / "child.pid"
    script = "import os,pathlib,sys,time; pathlib.Path(sys.argv[1]).write_text(str(os.getpid())); time.sleep(10)"
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(worker.child, job["id"], [sys.executable, "-c", script, str(pidfile)])
        deadline = time.monotonic() + 3
        while not pidfile.exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        assert pidfile.exists()
        pid = int(pidfile.read_text())
        services.downloads_cancel(job["id"], "cancel-running")
        with pytest.raises(Interrupted):
            future.result(timeout=5)
        with pytest.raises(ProcessLookupError):
            os.kill(pid, 0)


def test_download_filters_precede_pagination_and_history_keeps_cached_context(acquisition):
    services, worker, ids = acquisition
    page = services.downloads_list(limit=1, contains=["Other"], filter_options=True)
    assert page["total"] == 1
    assert page["items"][0]["track_id"] == ids[1]
    assert page["filter_options"]["artists"]
    assert services.downloads_list(contains=["missing"])["total"] == 0
    job = enqueue(services, ids[1])
    worker.update(job["id"], status="succeeded")
    services.tracks_review(ids[1], "down")
    history = services.downloads_list("history", search="Other")
    assert history["total"] == 1
    assert history["items"][0]["track"]["facts"]["latest_sets"]
    assert history["items"][0]["track"]["links"][0]["url"] == "https://tidal.com/track/100"
    assert services.downloads_list("history", search="Song")["total"] == 0
    assert services.downloads_list("history", search="%")["total"] == 0


def test_on_deck_requires_tidal_match_before_pagination(acquisition):
    services, _, ids = acquisition
    with services.db.connect() as conn:
        conn.execute("DELETE FROM track_links WHERE track_id=?", (ids[0],))
    page = services.downloads_list(limit=1)
    assert page["total"] == 1
    assert [row["track_id"] for row in page["items"]] == [ids[1]]
    assert page["items"][0]["reviewed_at"]
    assert services.downloads_list(limit=1, offset=1)["items"] == []


def test_streamrip_has_no_separate_login_or_credential_field(acquisition):
    services, _, _ = acquisition
    row = next(row for row in services.integrations_list() if row["name"] == "streamrip")
    assert "login" not in row["capabilities"]
    assert "config_path" not in {field["key"] for field in row["fields"]}
    with pytest.raises(ValueError, match="No integration"):
        services.integrations_login("streamrip")


def test_download_readiness_uses_provider_connection_without_auth_calls(acquisition, monkeypatch):
    from crate_digger.acquisition.service import ready

    services, _, _ = acquisition
    monkeypatch.setattr(Tidal, "download_session", lambda _: pytest.fail("Reads must stay local"))
    monkeypatch.setattr(Tidal, "health", lambda _: ["Sign in"])
    assert "provider" in ready(services)
    monkeypatch.setattr(Tidal, "health", lambda _: [])
    assert ready(services) is None
    services.config.providers["tidal"].enabled = False
    assert "provider" in ready(services)


def test_download_hands_off_session_only_in_private_child_request(acquisition, monkeypatch):
    services, worker, ids = acquisition
    job = enqueue(services, ids[0])
    calls = []

    def child(job_id, command, request=None):
        calls.append(request)
        assert request["session"] == {"access_token": "fixture-access", "user_id": "42"}
        assert "auth" not in request and "config" not in request
        raise ValueError("stop after private hand-off")

    monkeypatch.setattr(worker, "child", child)
    worker.execute(job["id"])
    assert len(calls) == 1
    assert "fixture-access" not in json.dumps(services.downloads_show(job["id"]))
    with services.db.read() as conn:
        for table in ("download_jobs", "download_requests", "download_events", "runs"):
            assert "fixture-access" not in str(
                [tuple(row) for row in conn.execute(f"SELECT * FROM {table}")]
            )


def test_download_authentication_failure_blocks_jobs_and_names_provider(acquisition, monkeypatch):
    services, worker, ids = acquisition
    jobs = [enqueue(services, tid, str(tid)) for tid in ids]

    def expired(_):
        raise RuntimeError("fixture-secret")

    monkeypatch.setattr(Tidal, "download_session", expired)
    monkeypatch.setattr(
        worker, "child", lambda *args: pytest.fail("Invalid account must not download")
    )
    worker.execute(jobs[0]["id"])
    for job in jobs:
        saved = services.downloads_show(job["id"])
        assert saved["status"] == "blocked"
        assert "provider" in saved["error"]
        assert "fixture-secret" not in json.dumps(saved)


def test_history_uses_library_filters_before_paging_after_review_clear(acquisition):
    services, worker, ids = acquisition
    for tid in ids:
        worker.update(
            enqueue(services, tid, key=f"history-{tid}")["id"],
            status="failed" if tid == ids[1] else "succeeded",
        )
    services.tracks_review(ids[1], "clear")
    with services.db.read() as conn:
        selector = services.db.people.find(conn, "Selector")["id"]
    page = services.downloads_list(
        "history", limit=1, contains=["Other"], artists=[selector], genres=[0], filter_options=True
    )
    assert page["total"] == 1
    assert page["items"][0]["track_id"] == ids[1]
    assert "_filter_people" not in page["items"][0]["track"]
    assert "Selector" in {p["name"] for p in page["filter_options"]["artists"]}
    assert services.downloads_list("history", limit=1, offset=1, contains=["Other"])["items"] == []
    assert services.downloads_list("history", contains=["Selector"])["total"] == 2
    assert services.downloads_list("history", artists=[999999])["total"] == 0
    assert services.downloads_list("history", limit=1)["failed"] == 1
    failures = services.downloads_list("history", outcomes=["failed"], limit=1)
    assert failures["failed"] == failures["total"] == 1
    assert failures["items"][0]["track_id"] == ids[1]
    assert (
        services.downloads_list("history", outcomes=["succeeded"], contains=["Other"])["total"] == 0
    )
    with pytest.raises(ValueError, match="History"):
        services.downloads_list("history", outcomes=["running"])


@pytest.mark.parametrize("outcome", ["ready", "denied", "malformed", "timeout"])
def test_streamrip_connection_test_uses_private_shared_session(acquisition, monkeypatch, outcome):
    from crate_digger.integrations.streamrip import plugin

    services, _, _ = acquisition
    captured = []

    def run(command, **kwargs):
        payload = json.loads(kwargs["input"])
        captured.append(payload)
        assert "fixture-access" not in str(command)
        assert payload["mode"] == "check"
        assert payload["session"] == {"access_token": "fixture-access", "user_id": "42"}
        assert "CRATE_DIGGER_TEST_KEY" not in kwargs["env"]
        if outcome == "timeout":
            raise subprocess.TimeoutExpired(command, 30, output="fixture-access")
        output = (
            {"result": {"checked": True}} if outcome == "ready" else {"error": "fixture-access"}
        )
        return subprocess.CompletedProcess(
            command,
            0 if outcome == "ready" else 1,
            "fixture-access" if outcome == "malformed" else json.dumps(output),
            "",
        )

    monkeypatch.setattr(plugin.subprocess, "run", run)
    result = services.integrations_check("downloader", "streamrip")
    assert result["status"] == ("done" if outcome == "ready" else "failed")
    assert len(captured) == 1
    assert "fixture-access" not in json.dumps(result)
    with services.db.read() as conn:
        assert not conn.execute("SELECT 1 FROM download_jobs").fetchone()


def test_download_location_check_probes_access_and_cleans_up(acquisition):
    services, _, _ = acquisition
    root = services.config.importers["beets"].library
    before = set(root.iterdir())
    result = services.integrations_check("importer", "beets")
    assert result["status"] == "done"
    assert "Download location" in result["message"]
    assert set(root.iterdir()) == before


def test_download_location_check_reports_write_failure(acquisition, monkeypatch):
    from crate_digger.integrations.beets import plugin

    services, _, _ = acquisition

    def denied(*args, **kwargs):
        raise PermissionError("private filesystem detail")

    monkeypatch.setattr(plugin, "NamedTemporaryFile", denied)
    result = services.integrations_check("importer", "beets")
    assert result["status"] == "failed"
    assert "not writable" in result["message"]
    assert "private filesystem detail" not in json.dumps(result)


def test_download_activity_tracks_retries_completion_and_cancellation(acquisition):
    services, worker, ids = acquisition
    with services.operation_lock:
        job = enqueue(services, ids[0], "activity")
    runs = services.runs_list(kind="downloads-add", integration="tidal")
    assert len(runs) == 1
    run_id = runs[0]["id"]
    assert runs[0]["status"] == "running"
    assert runs[0]["result"]["download"]["id"] == job["id"]
    with services.db.connect() as conn:
        services.db.runs.fail_interrupted(conn)
    assert services.runs_show(run_id)["status"] == "running"
    worker.update(job["id"], status="failed", error="Transfer interrupted")
    assert services.runs_list(kind="downloads-add", status="issues")[0]["id"] == run_id
    services.downloads_retry(job["id"], "retry-activity")
    assert services.runs_show(run_id)["status"] == "running"
    worker.update(job["id"], status="succeeded", detail={"verify_import": {"size": 1234}})
    saved = services.runs_show(run_id)
    assert saved["status"] == "done"
    assert saved["result"]["download"]["detail"]["verify_import"]["size"] == 1234
    assert len(services.runs_list(kind="downloads-add")) == 1
    second = enqueue(services, ids[1], "cancel-activity")
    services.downloads_cancel(second["id"], "cancel")
    cancelled = services.runs_list(kind="downloads-add")[0]
    assert cancelled["status"] == "done"
    assert cancelled["result"]["cancelled"] is True


def test_download_activity_migration_backfills_history_in_date_order(acquisition):
    from crate_digger.db.migrations import MIGRATIONS

    services, worker, ids = acquisition
    job = enqueue(services, ids[0], "old-download")
    worker.update(job["id"], status="succeeded")
    with services.db.connect() as conn:
        conn.execute("DROP TRIGGER download_activity_insert")
        conn.execute("DROP TRIGGER download_activity_update")
        conn.execute("DROP INDEX runs_download_job")
        conn.execute("DROP INDEX runs_activity_order")
        conn.execute("DELETE FROM runs WHERE kind='downloads-add'")
        conn.execute("UPDATE download_jobs SET created_at='2020-01-01T00:00:00+00:00'")
        newest = services.db.runs.start(conn, "integrations-check", {"name": "tidal"})
        services.db.runs.finish(conn, newest, "done")
        activity_migration = next(
            script for script in MIGRATIONS if "CREATE TRIGGER download_activity_insert" in script
        )
        conn.executescript(activity_migration)
    page = services.runs_list(limit=1)
    assert page[0]["id"] == newest
    following = services.runs_list(limit=1, before=newest)
    assert following[0]["kind"] == "downloads-add"
    assert following[0]["status"] == "done"
    assert following[0]["result"]["download"]["id"] == job["id"]
    services.db.migrate()
    assert len(services.runs_list(kind="downloads-add")) == 1
