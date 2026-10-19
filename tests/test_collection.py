from __future__ import annotations

import os
from pathlib import Path

import pytest

from crate_digger.app.config import AppConfig
from crate_digger.app.runner import Runner
from crate_digger.app.services import Services
from crate_digger.collection.source import CollectionRead, CollectionSource
from crate_digger.collection.sync import CollectionSyncError
from crate_digger.db import Database
from crate_digger.integrations import REGISTRY
from crate_digger.integrations.rekordbox import source as rekordbox_source
from crate_digger.integrations.rekordbox.plugin import RekordboxConfig
from crate_digger.integrations.rekordbox.source import select_rekordbox_source
from crate_digger.models.owned import OwnedTrack
from crate_digger.plugins import PluginConfig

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
    write_db(source / "masterPlaylists6.xml", 500)
    config = RekordboxConfig(db_dir=source, copy_dir=tmp_path / "copies", xml_path=FIXTURE)
    healthy = {"master.db", "master.backup2.db"}
    monkeypatch.setattr(
        rekordbox_source, "_master_db_passes_check", lambda path: path.name in healthy
    )

    kind, readable, original = select_rekordbox_source(config)

    assert (kind, original.name) == ("master_db", "master.backup2.db")
    assert readable.parent == tmp_path / "copies"
    assert (readable.parent / "masterPlaylists6.xml").is_file()
    assert {p.name: p.stat().st_mtime for p in source.iterdir()} == {
        "master.db": 1_000,
        "master.backup.db": 3_000,
        "master.backup2.db": 2_000,
        "masterPlaylists6.xml": 500,
    }


def test_xml_is_the_fallback(tmp_path, monkeypatch) -> None:
    source = tmp_path / "rekordbox"
    source.mkdir()
    write_db(source / "master.db", 1_000)
    monkeypatch.setattr(rekordbox_source, "_master_db_passes_check", lambda path: False)
    config = RekordboxConfig(db_dir=source, copy_dir=tmp_path / "copies", xml_path=FIXTURE)

    assert select_rekordbox_source(config)[0] == "xml"
    with pytest.raises(FileNotFoundError):
        select_rekordbox_source(config.model_copy(update={"mode": "master_db"}))


class ShelfConfig(PluginConfig):
    tracks: list[dict] = []
    fail: bool = False


class Shelf(CollectionSource):
    """A collection registered only in tests, reading tracks from its own config."""

    name = "shelf"
    label = "test shelf"
    config_model = ShelfConfig
    config: ShelfConfig

    def describe(self) -> str:
        return "the test shelf"

    def read(self) -> CollectionRead:
        if self.config.fail:
            raise OSError("shelf unreachable")
        tracks = [OwnedTrack(collection=self.name, **track) for track in self.config.tracks]
        return CollectionRead(tracks, "shelf")


@pytest.fixture
def shelf(monkeypatch) -> None:
    monkeypatch.setitem(REGISTRY.plugins, ("collection", "shelf"), Shelf)


def services(tmp_path: Path, **collections: dict) -> Services:
    """Services over the rekordbox XML fixture.

    Sections given come first, in keyword order; defaults fill in the rest.
    """
    root = tmp_path / "music" / "Collection"
    root.mkdir(parents=True, exist_ok=True)
    defaults = {"rekordbox": {"mode": "xml", "xml_path": str(FIXTURE)}}
    config = AppConfig.model_validate(
        {
            "library": {
                "root": str(root),
                "path_map": {"/Users/Ryan/Music": str(tmp_path / "music")},
                "ignored_genres": ["House"],
            },
            "collections": collections
            | {k: v for k, v in defaults.items() if k not in collections},
            "database": {"path": str(tmp_path / "db.sqlite")},
        }
    )
    return Services(config)


def owned(db: Database) -> dict[str, dict]:
    with db.connect() as conn:
        rows = conn.execute("SELECT * FROM tracks WHERE owned = 1").fetchall()
    return {f"{row['artist']} - {row['title']}": dict(row) for row in rows}


def shelf_track(artist: str, title: str, root: Path, **fields) -> dict:
    return {"artist": artist, "title": title, "location": str(root / f"{title}.mp3")} | fields


def test_sync_maps_paths_filters_and_marks_owned(tmp_path) -> None:
    app = services(tmp_path)

    result = app.collection_sync()
    again = app.collection_sync()

    assert result["collections"]["rekordbox"]["tracks"] == 3 and result["owned_tracks"] == 3
    assert again == result
    row = owned(app.db)["Anti Up, Chris Lake - Do You Know"]
    assert row["rating"] == 5 and row["bpm"] == 128.0
    assert row["location"] == str(tmp_path / "music/Collection/Anti Up/Do You Know.m4a")


def test_a_registered_collection_syncs_alongside_the_others(tmp_path, shelf) -> None:
    root = tmp_path / "music" / "Collection"
    app = services(tmp_path, shelf={"tracks": [shelf_track("Odd Mob", "Get Up", root)]})

    result = app.collection_sync()

    assert list(result["collections"]) == ["shelf", "rekordbox"]
    assert result["owned_tracks"] == 4 and "Odd Mob - Get Up" in owned(app.db)
    assert [i["name"] for i in app.integrations_list() if i["kind"] == "collection"] == [
        "rekordbox",
        "files",
        "shelf",
    ]


def test_disabling_a_collection_removes_only_its_ownership(tmp_path, shelf) -> None:
    root = tmp_path / "music" / "Collection"
    tracks = [shelf_track("Odd Mob", "Get Up", root), shelf_track("Sammy Virji", "Late Tune", root)]
    services(tmp_path, shelf={"tracks": tracks}).collection_sync()

    app = services(tmp_path, shelf={"tracks": tracks, "enabled": False})
    result = app.collection_sync()

    assert "shelf" not in result["collections"]
    assert set(owned(app.db)) == {
        "Sammy Virji - Late Tune",
        "Anti Up, Chris Lake - Do You Know",
        "Chase & Status - Baddadan",
    }
    with app.db.connect() as conn:
        assert app.db.owned.counts(conn) == {"rekordbox": 3}


def test_a_failing_collection_keeps_its_tracks_and_fails_the_run(tmp_path, shelf) -> None:
    root = tmp_path / "music" / "Collection"
    services(tmp_path, shelf={"tracks": [shelf_track("Odd Mob", "Get Up", root)]}).collection_sync()
    app = services(tmp_path, shelf={"fail": True})
    with app.db.connect() as conn:
        conn.execute("UPDATE tracks SET owned = 0")

    run = Runner(app).run("collection-sync", {})

    assert run["status"] == "failed"
    assert "test shelf: shelf unreachable" in run["error"]
    assert {"Odd Mob - Get Up", "Sammy Virji - Late Tune"} <= set(owned(app.db))


def test_legacy_ownership_lasts_until_every_collection_has_synced(tmp_path, shelf) -> None:
    app = services(tmp_path, shelf={"fail": True})
    with app.db.connect() as conn:
        conn.execute("DELETE FROM owned_copies")
        app.db.tracks.upsert(conn, "Old Artist", "Old Tune", owned=True, genre="Garage")
        conn.execute(
            "INSERT INTO owned_copies (track_id, collection, genre, synced_at) "
            "SELECT id, 'legacy', genre, updated_at FROM tracks WHERE owned = 1"
        )

    with pytest.raises(CollectionSyncError, match="test shelf"):
        app.collection_sync()
    assert "Old Artist - Old Tune" in owned(app.db)

    # The shelf is healthy now but remains enabled: syncing only rekordbox is still partial.
    app = services(tmp_path, shelf={"fail": False})
    assert set(app.config.enabled_collections()) == {"rekordbox", "shelf"}
    app.collection_sync(collection="rekordbox")
    assert "Old Artist - Old Tune" in owned(app.db)

    app.collection_sync()
    assert "Old Artist - Old Tune" not in owned(app.db)


def test_the_first_collection_in_config_order_wins_each_field(tmp_path, shelf) -> None:
    root = tmp_path / "music" / "Collection"
    location = str(root / "Sammy Virji/Late Tune.flac")
    late_tune = shelf_track(
        "Sammy Virji",
        "Late Tune",
        root,
        genre="Garage",
        year=2025,
        bpm=131.0,
        rating=2,
        play_count=40,
        location=location,
        key=None,
    )
    rekordbox = {"mode": "xml", "xml_path": str(FIXTURE)}

    shelf_first = services(tmp_path, shelf={"tracks": [late_tune]}, rekordbox=rekordbox)
    shelf_first.collection_sync()
    row = owned(shelf_first.db)["Sammy Virji - Late Tune"]
    assert (row["genre"], row["year"], row["bpm"], row["rating"], row["play_count"]) == (
        "Garage",
        2025,
        131.0,
        2,
        40,
    )
    assert row["location"] == location
    assert row["musical_key"] == "8A"

    services(tmp_path, rekordbox=rekordbox, shelf={"tracks": [late_tune]}).collection_sync()
    row = owned(shelf_first.db)["Sammy Virji - Late Tune"]
    assert (row["genre"], row["year"], row["bpm"], row["rating"], row["play_count"]) == (
        "UKG",
        2024,
        132.0,
        0,
        9,
    )
    assert row["location"] == str(root / "Sammy Virji/Late Tune.m4a")


def test_old_config_keys_name_their_new_location() -> None:
    with pytest.raises(ValueError, match="collections.rekordbox"):
        AppConfig.model_validate({"rekordbox": {"source": "xml"}})
    with pytest.raises(ValueError, match="library.root"):
        AppConfig.model_validate({"library": {"music_path": "/music"}})
    with pytest.raises(ValueError, match="judge.openai_decisions"):
        AppConfig.model_validate({"decisions": {"model": "x"}})
    with pytest.raises(ValueError, match="Unknown collection 'serato'"):
        AppConfig.model_validate({"collections": {"serato": {}}})
