from pathlib import Path

import pytest
from conftest import FakeApi, add_set, enable, judge

from crate_digger.app.config import AppConfig
from crate_digger.app.services import Services
from crate_digger.collection.sync import CollectionSyncError
from crate_digger.integrations.files.plugin import Files, FilesConfig
from crate_digger.ranking.scorer import Ranker


def library(tmp_path: Path) -> Services:
    root = tmp_path / "music"
    root.mkdir()
    return Services(
        AppConfig.model_validate(
            {
                "library": {"root": str(root)},
                "database": {"path": str(tmp_path / "db")},
                "collections": {"rekordbox": {"enabled": False}, "files": {"enabled": True}},
            }
        )
    )


def test_downloaded_recording_is_excluded_before_judging_and_vip_stays_eligible(tmp_path):
    app = library(tmp_path)
    audio = app.config.library.root / "Chris Lorenzo - Appetite.m4a"
    audio.write_bytes(b"untouched audio")
    add_set(
        app.db,
        "https://test/set",
        ["Selector"],
        ["Chris Lorenzo - Appetite", "Chris Lorenzo - Appetite (VIP)"],
    )
    enable(app.db)
    api = FakeApi()
    result = app.collection_sync()
    assert result["owned_tracks"] == 1
    queue = Ranker(app.db, judge(app.db, api)).queue()
    assert [t["title"] for t in queue["items"]] == ["Appetite (VIP)"]
    assert len(api.requests) == 1
    assert audio.read_bytes() == b"untouched audio"
    # Removing a file updates only derived ownership; the discovered track still exists.
    audio.unlink()
    app.collection_sync()
    assert len(Ranker(app.db).corpus.candidates()) == 2


def test_missing_or_unreadable_folder_preserves_previous_copies(tmp_path, monkeypatch):
    app = library(tmp_path)
    root = app.config.library.root
    (root / "Artist - Song.mp3").touch()
    app.collection_sync()

    def denied(*args, onerror, **kwargs):
        onerror(PermissionError("subfolder unreadable"))

    with monkeypatch.context() as patch:
        patch.setattr("crate_digger.integrations.files.plugin.os.walk", denied)
        with pytest.raises(CollectionSyncError, match="subfolder unreadable"):
            app.collection_sync()
    root.rename(root.with_name("unmounted"))
    with pytest.raises(CollectionSyncError, match="Collection folder not found"):
        app.collection_sync()
    with app.db.connect() as conn:
        assert app.db.owned.counts(conn) == {"files": 1}
        assert conn.execute("SELECT owned FROM tracks").fetchone()[0] == 1


def test_folder_scan_preserves_versions_and_reports_unrecognised_names(tmp_path):
    app = library(tmp_path)
    root = app.config.library.root
    nested = root / "new"
    nested.mkdir()
    (nested / "Artist - Song - Someone Remix.FLAC").touch()
    (root / "unknown.mp3").touch()
    (root / "Artist - Not audio.txt").touch()
    (root / "Artist - Outside.mp3").symlink_to(tmp_path / "outside.mp3")
    source = Files(FilesConfig(enabled=True), app.config.library)
    result = source.read()
    assert [(t.artist, t.title) for t in result.tracks] == [("Artist", "Song - Someone Remix")]
    assert "1 audio filenames" in result.source
