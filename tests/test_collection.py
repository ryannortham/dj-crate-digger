from __future__ import annotations

import os
from pathlib import Path

import pytest

from crate_digger.app.config import AppConfig, RekordboxConfig
from crate_digger.collection.sync import sync
from crate_digger.db import Database
from crate_digger.integrations.rekordbox import source as rekordbox_source
from crate_digger.integrations.rekordbox.source import select_rekordbox_source

FIXTURE = Path(__file__).parent / "fixtures" / "rekordbox_demo.xml"


def write_db(path: Path, mtime: int) -> None:
    path.write_bytes(b"not a real database")
    os.utime(path, (mtime, mtime))


def test_newest_healthy_database_wins_and_sources_are_untouched(tmp_path, monkeypatch) -> None:
    source = tmp_path / "rekordbox"
    source.mkdir()
    write_db(source / "master.db", 1_000)
    write_db(source / "master.backup.db", 3_000)
    write_db(source / "master.backup2.db", 2_000)
    config = RekordboxConfig(db_dir=source, copy_dir=tmp_path / "copies", xml_path=FIXTURE)
    healthy = {"master.db", "master.backup2.db"}
    monkeypatch.setattr(
        rekordbox_source, "_master_db_passes_check", lambda path: path.name in healthy
    )

    kind, readable, original = select_rekordbox_source(config)

    assert (kind, original.name) == ("master_db", "master.backup2.db")
    assert readable.parent == tmp_path / "copies"
    assert {p.name: p.stat().st_mtime for p in source.iterdir()} == {
        "master.db": 1_000,
        "master.backup.db": 3_000,
        "master.backup2.db": 2_000,
    }


def test_xml_is_the_fallback(tmp_path, monkeypatch) -> None:
    source = tmp_path / "rekordbox"
    source.mkdir()
    write_db(source / "master.db", 1_000)
    monkeypatch.setattr(rekordbox_source, "_master_db_passes_check", lambda path: False)
    config = RekordboxConfig(db_dir=source, copy_dir=tmp_path / "copies", xml_path=FIXTURE)

    assert select_rekordbox_source(config)[0] == "xml"
    with pytest.raises(FileNotFoundError):
        select_rekordbox_source(config.model_copy(update={"source": "master_db"}))


def test_sync_maps_paths_filters_and_marks_owned(tmp_path) -> None:
    config = AppConfig.model_validate(
        {
            "library": {
                "music_path": "/music/Collection",
                "path_map": {"/Users/Ryan/Music": "/music"},
                "ignored_genres": ["House"],
            },
            "rekordbox": {"source": "xml", "xml_path": str(FIXTURE)},
        }
    )
    db = Database(tmp_path / "db.sqlite")
    db.migrate()

    result = sync(config, db)
    again = sync(config, db)

    assert result["rekordbox_tracks"] == 3 and result["owned_tracks"] == 3
    assert again == result
    with db.connect() as conn:
        row = db.tracks.find(conn, "Anti Up, Chris Lake", "Do You Know")
    assert row["owned"] == 1 and row["rating"] == 5
    assert row["location"] == "/music/Collection/Anti Up/Do You Know.m4a"
