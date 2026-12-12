import hashlib
import json
import ssl
import threading
import urllib.error
import urllib.request
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from pydantic import ValidationError

from collection_host.pairing import prepare, register
from collection_host.readers import copy_stable
from collection_host.service import Host, Server
from collection_host.state import State, atomic, verifier
from collection_host.wire import Snapshot


@pytest.fixture
def state(tmp_path):
    state = State(tmp_path / "state")
    state.config["collections"] = [
        {
            "collection_id": str(uuid4()),
            "reader": "fixture",
            "label": "Second app",
            "tracks": [{"source_id": "1", "artist": "Artist", "title": "Song"}],
        }
    ]
    atomic(state.config_path, json.dumps(state.config).encode())
    state.data["connections"][verifier("test-credential")] = {"revoked": False}
    state.save()
    return state


def test_generic_snapshot_and_unknown_fields(state):
    host = Host(state)
    key = next(iter(host.collections))
    data = json.loads(host.snapshot(key))
    assert data["history"] is None
    assert data["source"]["fallback"] is False
    data["future_optional"] = True
    assert Snapshot.model_validate(data).tracks[0].source_id == "1"
    assert json.loads(host.snapshot(key))["snapshot_id"] != data["snapshot_id"]
    data["tracks"] *= 2
    with pytest.raises(ValidationError):
        Snapshot.model_validate(data)
    data["tracks"] = []
    data["history"] = []
    assert Snapshot.model_validate(data).history == []
    data["schema_version"] = 2
    with pytest.raises(ValidationError):
        Snapshot.model_validate(data)


def test_limits_busy_and_no_old_success(state):
    host = Host(state)
    key = next(iter(host.collections))
    host.snapshot(key)
    state.limits["response_bytes"] = 10
    with pytest.raises(RuntimeError):
        host.snapshot(key)
    with host.locks[key], pytest.raises(RuntimeError):
        host.snapshot(key)
    with pytest.raises(KeyError):
        host.snapshot("../../etc/passwd")


def test_copy_wal_and_original_preserved(tmp_path):
    source = tmp_path / "master.db"
    wal = tmp_path / "master.db-wal"
    source.write_bytes(b"disposable database")
    wal.write_bytes(b"committed wal")
    staging = tmp_path / "copy"
    staging.mkdir()
    before = [p.read_bytes() for p in (source, wal)]
    assert copy_stable(source, staging, 1000).read_bytes() == before[0]
    assert (staging / wal.name).read_bytes() == before[1]
    assert [p.read_bytes() for p in (source, wal)] == before
    with pytest.raises(RuntimeError):
        copy_stable(source, staging, 1)


def test_moving_copy_rejected(tmp_path, monkeypatch):
    import collection_host.readers as readers

    source = tmp_path / "master.db"
    source.write_bytes(b"before")
    staging = tmp_path / "copy"
    staging.mkdir()
    real_copy = readers.shutil.copyfile

    def moving(src, dst):
        real_copy(src, dst)
        src.write_bytes(b"after!")

    monkeypatch.setattr(readers.shutil, "copyfile", moving)
    with pytest.raises(RuntimeError):
        copy_stable(source, staging, 100)


def material():
    return {
        "schema_version": 1,
        "origin": "https://example.test",
        "attempt_id": str(uuid4()),
        "token": "temporary-enrolment",
        "expires_at": (datetime.now(UTC) + timedelta(minutes=15)).isoformat(),
    }


class Reply:
    def __init__(self, data):
        self.data = data

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def read(self, limit):
        return json.dumps(self.data).encode()


class Registrar:
    def __init__(self):
        self.requests = []
        self.fail = True

    def open(self, request, timeout):
        payload = json.loads(request.data)
        self.requests.append(payload)
        if self.fail:
            raise OSError("acknowledgement lost")
        return Reply(
            {
                "attempt_id": payload["attempt_id"],
                "connection_id": str(uuid4()),
                "status": "registered",
            }
        )


def test_pair_retry_restart_and_verifier_only(state):
    pairing = material()
    prepare(state, pairing)
    registrar = Registrar()
    with pytest.raises(OSError):
        register(state, registrar)
    restarted = State(state.directory)
    registrar.fail = False
    assert register(restarted, registrar)
    assert registrar.requests[0] == registrar.requests[1]
    secret = registrar.requests[0]["credential"]
    assert secret not in restarted.path.read_text()
    assert pairing["token"] not in restarted.path.read_text()
    assert state.authorised(secret)  # another process sees acknowledgement
    assert state.authorised(secret, revoke=True)
    assert restarted.authorised(secret, revoke=True)
    assert not restarted.authorised(secret)
    assert State(state.directory).data["host_id"] == state.data["host_id"]


def test_expired_and_changed_pairing(state):
    pairing = material()
    prepare(state, pairing)
    prepare(state, pairing)
    with pytest.raises(ValueError):
        prepare(state, pairing | {"token": "changed"})
    with pytest.raises(ValueError):
        prepare(state, pairing | {"expires_at": "2000-01-01T00:00:00Z"})
    with pytest.raises(ValueError):
        prepare(state, pairing | {"origin": "http://example.test"})


def test_https_auth_revocation_and_wrong_identity(state, tmp_path):
    server = Server(("127.0.0.1", 0), Host(state))
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    base = f"https://127.0.0.1:{server.server_port}"
    context = ssl.create_default_context(cafile=str(state.cert))
    context.check_hostname = False  # test uses explicit trust anchor, host_id is CN
    opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=context))

    def request(path, token=None, method="GET"):
        headers = {"Authorization": "Bearer " + token} if token else {}
        return opener.open(urllib.request.Request(base + path, headers=headers, method=method))

    try:
        for token in (None, "wrong"):
            with pytest.raises(urllib.error.HTTPError) as error:
                request("/v1/collections", token)
            assert error.value.code == 401
        with request("/v1/collections", "test-credential") as result:
            assert len(json.load(result)["collections"]) == 1
        with pytest.raises(urllib.error.URLError):
            urllib.request.urlopen(base + "/v1/collections")
        for _ in range(2):
            with request("/v1/connections/current", "test-credential", "DELETE") as result:
                assert json.load(result)["status"] == "revoked"
        with pytest.raises(urllib.error.HTTPError) as error:
            request("/v1/collections", "test-credential")
        assert error.value.code == 401
    finally:
        server.shutdown()
        server.server_close()
        worker.join()


def test_certificate_persisted_and_protected(state):
    digest = hashlib.sha256(state.cert.read_bytes()).digest()
    assert hashlib.sha256(State(state.directory).cert.read_bytes()).digest() == digest
    if __import__("os").name != "nt":
        for path in (state.path, state.key, state.config_path):
            assert path.stat().st_mode & 0o077 == 0


def test_unmatched_history_and_reject_partial(state):
    host = Host(state)
    data = json.loads(host.snapshot(next(iter(host.collections))))
    data["history"] = [
        {
            "entry_id": "h1",
            "session_id": "s1",
            "source_track_id": "absent",
            "position": 0,
            "played_on": None,
            "raw_date": None,
            "date_precision": "unknown",
        }
    ]
    assert Snapshot.model_validate(data).history[0].source_track_id == "absent"
    del data["tracks"]
    with pytest.raises(ValidationError):
        Snapshot.model_validate(data)


def test_rekordbox_adaptation_fallback_and_no_partial(tmp_path, monkeypatch):
    from collection_host.integrations import rekordbox
    from collection_host.readers import RekordboxReader
    from collection_host.state import DEFAULT_LIMITS

    primary = tmp_path / "master.db"
    primary.write_bytes(b"primary")
    backup = tmp_path / "master.backup.db"
    backup.write_bytes(b"fallback")
    opened = []

    def validate(path):
        opened.append(path)
        assert path.parent != tmp_path
        if path.read_bytes() == b"primary":
            raise RuntimeError("corrupt")

    monkeypatch.setattr(rekordbox, "validate_copy", validate)
    monkeypatch.setattr(
        rekordbox,
        "parse_master_db",
        lambda p: [
            rekordbox.RekordboxTrack(
                artist="Maker",
                title="Song",
                source_id="1",
                rating=None,
                credits=(("Remixer", "remix"),),
            ),
            rekordbox.RekordboxTrack(artist="Loopmasters", title="Sample", source_id="2"),
        ],
    )
    monkeypatch.setattr(rekordbox, "parse_history", lambda p: [])
    with pytest.raises(RuntimeError):
        RekordboxReader.read({"path": str(tmp_path)}, DEFAULT_LIMITS)
    tracks, history, source = RekordboxReader.read(
        {"path": str(tmp_path), "allow_fallback": True}, DEFAULT_LIMITS
    )
    assert source.fallback and source.description == backup.name
    assert len(tracks) == 1 and tracks[0].rating is None
    assert tracks[0].credits == [["Remixer", "remix"]]
    assert history == []
    assert all(not p.exists() for p in opened)


def test_large_fixture_limit_fails_atomically(state):
    state.config["collections"][0]["tracks"] = [
        {"source_id": str(i), "artist": "Artist", "title": "Song"} for i in range(10001)
    ]
    state.limits["tracks"] = 10000
    host = Host(state)
    with pytest.raises(RuntimeError):
        host.snapshot(next(iter(host.collections)))


def test_enumeration_never_extracts(state, monkeypatch):
    from collection_host.readers import FixtureReader

    monkeypatch.setattr(FixtureReader, "read", lambda *a: pytest.fail("extraction in test"))
    assert Host(state).enumerate()["collections"][0]["available"]


def test_macos_worker_exit_waits_for_process_completion(monkeypatch):
    import sys
    from types import SimpleNamespace
    from unittest.mock import Mock

    from collection_host.resources import wait_for_capture

    class MissingProcess(Exception):
        pass

    process = Mock(pid=42)
    process.is_alive.side_effect = [True, True, False]
    stats = Mock()
    stats.memory_info.side_effect = MissingProcess()
    sample = Mock(side_effect=[MissingProcess(), stats])
    monkeypatch.setitem(
        sys.modules, "psutil", SimpleNamespace(Process=sample, NoSuchProcess=MissingProcess)
    )
    monkeypatch.setattr(sys, "platform", "darwin")
    wait_for_capture(process, 120, 1024)
    assert sample.call_count == 2
    assert any(call.args[0] > 0 for call in process.join.call_args_list)


def test_deadline_kills_worker(state):
    state.limits["seconds"] = 0.001
    host = Host(state)
    with pytest.raises(RuntimeError, match="deadline"):
        host.snapshot(next(iter(host.collections)))


def test_independent_revocation_preserves_other_connection(state):
    state.data["connections"][verifier("second")] = {"revoked": False}
    state.save()
    assert state.authorised("test-credential", revoke=True)
    assert state.authorised("second")


def test_published_contracts_match_runtime():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / "contracts"
    for path in root.glob("*-v1.json"):
        Snapshot.model_validate_json(path.read_text())
    assert (
        json.loads((root / "snapshot-v1.schema.json").read_text()) == Snapshot.model_json_schema()
    )


def test_explicit_certificate_renewal_retains_identity_and_revocations(state):
    before = state.cert.read_bytes()
    identity = state.data["host_id"]
    collections = state.config["collections"]
    state.renew_certificate()
    assert state.cert.read_bytes() != before
    restarted = State(state.directory)
    assert restarted.data["host_id"] == identity
    assert restarted.config["collections"] == collections
    assert not restarted.authorised("test-credential")
    assert restarted.authorised("test-credential", revoke=True)


def test_memory_limit_stops_capture(state):
    state.limits["memory_bytes"] = 1
    host = Host(state)
    with pytest.raises(RuntimeError, match="memory|resource"):
        host.snapshot(next(iter(host.collections)))
