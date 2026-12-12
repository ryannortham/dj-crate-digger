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

pytestmark = pytest.mark.usefixtures("rekordbox_database")


def write_db(path: Path, mtime: int) -> None:
    path.write_bytes(b"not a real database")
    os.utime(path, (mtime, mtime))


def test_newest_healthy_database_wins_and_sources_are_untouched(tmp_path, monkeypatch) -> None:
    source = tmp_path / "source-selection"
    source.mkdir()
    write_db(source / "master.db", 1_000)
    write_db(source / "master.backup.db", 3_000)
    write_db(source / "master.backup2.db", 2_000)
    write_db(source / "masterPlaylists6.xml", 500)
    config = RekordboxConfig(db_dir=source, copy_dir=tmp_path / "copies")
    healthy = {"master.db", "master.backup2.db"}
    monkeypatch.setattr(
        rekordbox_source, "_master_db_passes_check", lambda path: path.name in healthy
    )

    readable, original = select_rekordbox_source(config)

    assert original.name == "master.backup2.db"
    assert readable.parent == tmp_path / "copies"
    assert (readable.parent / "masterPlaylists6.xml").is_file()
    assert {p.name: p.stat().st_mtime for p in source.iterdir()} == {
        "master.db": 1_000,
        "master.backup.db": 3_000,
        "master.backup2.db": 2_000,
        "masterPlaylists6.xml": 500,
    }


@pytest.mark.parametrize("has_database", [False, True])
def test_missing_or_unhealthy_database_fails(tmp_path, monkeypatch, has_database) -> None:
    source = tmp_path / "source-selection"
    source.mkdir()
    if has_database:
        write_db(source / "master.db", 1_000)
    monkeypatch.setattr(rekordbox_source, "_master_db_passes_check", lambda path: False)
    config = RekordboxConfig(db_dir=source, copy_dir=tmp_path / "copies")

    with pytest.raises(FileNotFoundError, match="No readable rekordbox database"):
        select_rekordbox_source(config)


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
    """Services using only temporary collection sources and an isolated database."""
    collections["rekordbox"] = {
        "db_dir": str(tmp_path / "rekordbox"),
        "copy_dir": str(tmp_path / "copies"),
        **collections.get("rekordbox", {}),
    }
    config = AppConfig.model_validate(
        {
            "library": {"ignored_genres": ["House"]},
            "collections": collections,
            "database": {"path": str(tmp_path / "db.sqlite")},
        }
    )
    return Services(config)


def owned(db: Database) -> dict[str, dict]:
    with db.connect() as conn:
        rows = conn.execute("SELECT * FROM tracks WHERE owned = 1").fetchall()
    return {f"{row['artist']} - {row['title']}": dict(row) for row in rows}


def shelf_track(artist: str, title: str, **fields) -> dict:
    return {"artist": artist, "title": title} | fields


def test_sync_keeps_database_locations_filters_genres_and_marks_owned(tmp_path) -> None:
    app = services(tmp_path)

    result = app.collection_sync()
    again = app.collection_sync()

    assert result["collections"]["rekordbox"]["tracks"] == 3 and result["owned_tracks"] == 3
    assert again == result
    row = owned(app.db)["Anti Up, Chris Lake - Do You Know"]
    assert row["rating"] == 5 and row["bpm"] == 128.0
    assert row["location"] == "/Music/Anti Up, Chris Lake/Do You Know.m4a"


def test_database_ownership_does_not_require_a_music_folder(tmp_path, rekordbox_database) -> None:
    rekordbox_database.contents[0].FolderPath = "/Volumes/External/Late Tune.m4a"
    rekordbox_database.contents[1].FolderPath = None
    app = services(tmp_path)

    assert app.collection_sync()["owned_tracks"] == 3
    rows = owned(app.db)
    assert rows["Sammy Virji - Late Tune"]["location"] == "/Volumes/External/Late Tune.m4a"
    assert rows["Anti Up, Chris Lake - Do You Know"]["location"] is None
    assert rekordbox_database.opened == rekordbox_database.closed


def test_collection_genres_become_known_good_buckets_without_model_calls(
    tmp_path, rekordbox_database, monkeypatch
):
    from crate_digger.db.identity import TrackIdentity
    from crate_digger.genres import collection
    from crate_digger.genres.engine import GenreContext, references

    rekordbox_database.contents[0].GenreName = "Future Garage"
    app = services(tmp_path)
    app.genres_set("policy", {"automatic_admission": False, "minimum_recordings": 10000})
    monkeypatch.setattr(app, "judge_backend", lambda: pytest.fail("Sync must not judge genres"))
    app.collection_sync()
    with app.db.read() as conn:
        tid = conn.execute("SELECT id FROM tracks WHERE title='Late Tune'").fetchone()[0]
        assert app.db.genres.assignment(conn, [tid])["label"] == "Future Garage"
        assert app.db.genres.assignment(conn, [tid])["basis"] == "collection"
        assert (
            conn.execute("SELECT origin FROM genre_buckets WHERE name='Future Garage'").fetchone()[
                0
            ]
            == "collection"
        )
        assert conn.execute("SELECT count(*) FROM genre_answers").fetchone()[0] == 0
        identity = TrackIdentity.load(conn)
        labels = collection.labels(app, conn, identity)
        context = GenreContext.load(app, conn)
        examples = references(identity, [], set(), labels, context)
        assert any("Future Garage" in genres for genres in examples.values())
        excluded = references(identity, [identity.representative[tid]], set(), labels, context)
        assert all("Future Garage" not in genres for genres in excluded.values())


def test_collection_genre_changes_refresh_known_labels_and_removal_drops_stale_evidence(
    tmp_path, rekordbox_database
):
    app = services(tmp_path)
    app.collection_sync()
    tid = owned(app.db)["Sammy Virji - Late Tune"]["id"]
    rekordbox_database.contents[0].GenreName = "Future Garage"
    app.collection_sync()
    with app.db.read() as conn:
        assert app.db.genres.assignment(conn, [tid])["label"] == "Future Garage"
    rekordbox_database.contents[0].GenreName = None
    app.collection_sync()
    with app.db.read() as conn:
        assert app.db.genres.assignment(conn, [tid]) is None
        # Raw metadata follows the existing merge policy; missing copies cannot train the genre model.
        assert app.db.tracks.get(conn, tid)["genre"] == "Future Garage"
        assert conn.execute("SELECT 1 FROM genre_buckets WHERE name='Future Garage'").fetchone()


def test_collection_genres_preserve_owner_groupings_exclusions_retirement_and_overrides(
    tmp_path, rekordbox_database
):
    app = services(tmp_path)
    app.genres_set("bucket", {"name": "House"})
    with app.db.connect() as conn:
        house = conn.execute("SELECT id FROM genre_buckets WHERE name='House'").fetchone()[0]
        french = app.db.genres.concept(conn, "French House")
    app.genres_set("group", {"concept_id": french, "bucket_id": house})
    app.genres_set("exclusion", {"name": "Pop"})
    app.genres_set("bucket", {"name": "Retired style"})
    with app.db.read() as conn:
        retired = conn.execute(
            "SELECT id FROM genre_buckets WHERE name='Retired style'"
        ).fetchone()[0]
    app.genres_remove("bucket", {"id": retired})
    for row, genre in zip(
        rekordbox_database.contents, ["French House", "Pop", "Retired style"], strict=False
    ):
        row.GenreName = genre
    app.collection_sync()
    tid = owned(app.db)["Sammy Virji - Late Tune"]["id"]
    with app.db.read() as conn:
        assert app.db.genres.assignment(conn, [tid])["label"] == "House"
        assert not conn.execute(
            "SELECT 1 FROM genre_buckets WHERE name IN ('Pop','French House')"
        ).fetchone()
        assert (
            conn.execute("SELECT state FROM genre_buckets WHERE id=?", (retired,)).fetchone()[0]
            == "retired"
        )
    app.tracks_genre(tid, house)
    rekordbox_database.contents[0].GenreName = "New style"
    app.collection_sync()
    with app.db.read() as conn:
        assert app.db.genres.assignment(conn, [tid])["basis"] == "override"
        assert app.db.genres.assignment(conn, [tid])["label"] == "House"
        assert conn.execute("SELECT 1 FROM genre_buckets WHERE name='New style'").fetchone()


def test_collection_genre_precedence_changes_when_a_collection_is_disabled(tmp_path, shelf):
    app = services(
        tmp_path, shelf={"tracks": [shelf_track("Sammy Virji", "Late Tune", genre="Future Garage")]}
    )
    app.collection_sync()
    tid = owned(app.db)["Sammy Virji - Late Tune"]["id"]
    with app.db.read() as conn:
        assert app.db.genres.assignment(conn, [tid])["label"] == "Future Garage"
    app.config.collections["shelf"].enabled = False
    app.collection_sync()
    with app.db.read() as conn:
        assert app.db.genres.assignment(conn, [tid])["label"] == "UKG"


def test_collection_aliases_do_not_create_duplicate_buckets(tmp_path):
    app = services(tmp_path)
    app.genres_set("bucket", {"name": "UK Garage"})
    with app.db.read() as conn:
        cid = conn.execute("SELECT id FROM genre_concepts WHERE name='UK Garage'").fetchone()[0]
    app.genres_set("alias", {"name": "UKG", "concept_id": cid})
    app.collection_sync()
    tid = owned(app.db)["Sammy Virji - Late Tune"]["id"]
    with app.db.read() as conn:
        assert app.db.genres.assignment(conn, [tid])["label"] == "UK Garage"
        assert not conn.execute("SELECT 1 FROM genre_buckets WHERE name='UKG'").fetchone()


def test_successful_collection_genre_changes_survive_another_source_failure(tmp_path, shelf):
    app = services(tmp_path, shelf={"tracks": [shelf_track("Maker", "Tune", genre="Old style")]})
    app.collection_sync()
    app = services(tmp_path, shelf={"tracks": [shelf_track("Maker", "Tune", genre="New style")]})
    (tmp_path / "rekordbox" / "master.db").unlink()
    with pytest.raises(CollectionSyncError):
        app.collection_sync()
    tid = owned(app.db)["Maker - Tune"]["id"]
    with app.db.read() as conn:
        assert app.db.genres.assignment(conn, [tid])["label"] == "New style"


def test_bundled_samples_are_always_filtered(tmp_path, rekordbox_database) -> None:
    rekordbox_database.contents[0].ArtistName = "Loopmasters"
    app = services(tmp_path)

    assert app.collection_sync()["owned_tracks"] == 2
    app.config.collections["rekordbox"].skip_sampler = False
    assert app.collection_sync()["owned_tracks"] == 2
    assert "Loopmasters - Late Tune" not in owned(app.db)


def test_unreadable_database_preserves_previous_ownership(tmp_path, monkeypatch) -> None:
    # Even a failed read recomputes ownership from retained copies. Control the merge
    # clock so crossing a wall-clock second cannot change the full-row comparison.
    monkeypatch.setattr("crate_digger.db.owned.now", lambda: "2026-12-12T00:00:00+00:00")
    app = services(tmp_path)
    app.collection_sync()
    before = owned(app.db)
    with app.db.read() as conn:
        copies = conn.execute("SELECT * FROM owned_copies ORDER BY track_id").fetchall()
    assert copies
    (tmp_path / "rekordbox" / "master.db").unlink()

    with pytest.raises(CollectionSyncError, match="No readable rekordbox database"):
        app.collection_sync()
    assert owned(app.db) == before
    with app.db.read() as conn:
        assert conn.execute("SELECT * FROM owned_copies ORDER BY track_id").fetchall() == copies


def test_a_registered_collection_syncs_alongside_the_others(tmp_path, shelf) -> None:
    app = services(tmp_path, shelf={"tracks": [shelf_track("Odd Mob", "Get Up")]})

    result = app.collection_sync()

    assert list(result["collections"]) == ["shelf", "rekordbox"]
    assert result["owned_tracks"] == 4 and "Odd Mob - Get Up" in owned(app.db)
    assert [i["name"] for i in app.integrations_list() if i["kind"] == "collection"] == [
        "rekordbox",
        "shelf",
    ]


def test_disabling_a_collection_removes_only_its_ownership(tmp_path, shelf) -> None:
    tracks = [shelf_track("Odd Mob", "Get Up"), shelf_track("Sammy Virji", "Late Tune")]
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
    services(tmp_path, shelf={"tracks": [shelf_track("Odd Mob", "Get Up")]}).collection_sync()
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
    location = "/Other Music/Sammy Virji/Late Tune.flac"
    late_tune = shelf_track(
        "Sammy Virji",
        "Late Tune",
        genre="Garage",
        year=2025,
        bpm=131.0,
        rating=2,
        play_count=40,
        location=location,
        key=None,
    )
    rekordbox = {}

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
    assert row["location"] == "/Music/Sammy Virji/Late Tune.m4a"


def test_old_config_keys_name_their_new_location() -> None:
    with pytest.raises(ValueError, match="collections.rekordbox"):
        AppConfig.model_validate({"rekordbox": {"db_dir": "/rekordbox"}})
    with pytest.raises(ValueError, match="judge.openai_decisions"):
        AppConfig.model_validate({"decisions": {"model": "x"}})
    with pytest.raises(ValueError, match="Unknown collection 'serato'"):
        AppConfig.model_validate({"collections": {"serato": {}}})
