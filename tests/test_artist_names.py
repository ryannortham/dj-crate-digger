import sqlite3

import pytest
import yaml
from auth_helpers import create_owner_app as create_app
from conftest import add_set
from fastapi.testclient import TestClient

from crate_digger.app.config import AppConfig, load_config
from crate_digger.app.services import Services
from crate_digger.db.tracks import parse_credits
from crate_digger.text.normalise import safe_split_artists


def service(db):
    return Services(AppConfig.model_validate({"database": {"path": str(db.path)}}))


def credits(db, tid):
    with db.read() as conn:
        return {r["name"] for r in db.tracks.credits(conn, tid)}


def test_name_track_counts_are_local_and_count_equivalent_recordings_once(db):
    svc = service(db)
    svc.names_set("Main Artist", ["Variant Artist"], False)
    svc.names_set("Unused Artist", ["Unused Variant"], False)
    with db.connect() as conn:
        db.tracks.upsert(conn, "Variant Artist", "Song (Original Mix)")
        db.tracks.upsert(conn, "Variant Artist", "Song")
        db.tracks.upsert(conn, "Other Artist", "Another (Variant Artist Remix)")
        db.tracks.upsert(conn, "Main Artist & Variant Artist", "Collaboration")
    before = db.path.read_bytes()
    result = svc.names_list()
    assert result["track_counts"]["Main Artist"] == 3
    assert result["track_counts"]["Other Artist"] == 1
    assert result["track_counts"].get("Unused Artist", 0) == 0
    assert "Variant Artist" not in result["track_counts"]
    assert db.path.read_bytes() == before
    with TestClient(create_app(svc, token="fixture")) as client:
        response = client.get("/api/names", headers={"Authorization": "Bearer fixture"})
        assert response.json()["track_counts"] == result["track_counts"]


def test_keep_composite_reparses_only_its_credits_and_survives_restart(db):
    svc = service(db)
    with db.connect() as conn:
        tid = db.tracks.upsert(conn, "Truth x Lies & Other", "Song")
        standalone = db.tracks.upsert(conn, "Truth", "Solo")
        db.people.set_pref(conn, "Truth", "producer", "block")
        db.reviews.set(conn, tid, "up")
        db.reviews.refresh_taste(conn)
        frozen = db.settings.get(conn, "affinity_collection_snapshot")
        history = [tuple(r) for r in conn.execute("SELECT * FROM review_history")]
    before = db.path.read_bytes()
    preview = svc.names_set("Truth x Lies")
    assert db.path.read_bytes() == before
    assert len(preview["credit_changes"]) == 1
    assert not preview["applied"] and not preview["conflicts"]
    result = svc.names_set("Truth x Lies", dry_run=False)
    assert credits(db, tid) == {"Truth x Lies", "Other"}
    assert credits(db, standalone) == {"Truth"}
    assert svc.prefs_list()[0]["name"] == "Truth"
    assert [p["name"] for p in svc.people_search("lies", catalogue=False)["items"]] == [
        "Truth x Lies"
    ]
    with sqlite3.connect(result["backup"]) as backup:
        assert backup.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert (
            backup.execute(
                "SELECT COUNT(*) FROM settings WHERE key='artist_name_rules'"
            ).fetchone()[0]
            == 0
        )
    with db.read() as conn:
        assert db.settings.get(conn, "affinity_collection_snapshot") == frozen
        assert [tuple(r) for r in conn.execute("SELECT * FROM review_history")] == history
    restarted = service(db)
    with restarted.db.connect() as conn:
        new = restarted.db.tracks.upsert(conn, "Truth x Lies", "New")
    assert credits(db, new) == {"Truth x Lies"}
    assert restarted.names_set("Truth x Lies")["credit_changes"] == []
    restarted.names_remove("Truth x Lies", dry_run=False)
    assert credits(db, tid) == {"Truth", "Lies", "Other"}


def test_merge_full_variants_moves_evidence_settings_and_future_imports(db):
    svc = service(db)
    variants = ["OMNOM pres. HYPERBEAM", "OMNOM (Hyperbeam)"]
    add_set(db, "https://test/hyper", variants, [f"{variants[0]} - Song"])
    with db.connect() as conn:
        tid = conn.execute("SELECT id FROM tracks").fetchone()[0]
        original = db.tracks.upsert(conn, "OMNOM", "Solo")
        db.people.set_pref(conn, variants[0], "dj", "more")
        old_id = db.people.find(conn, variants[0])["id"]
        db.people.record_search_target_check(conn, old_id, "1001tracklists", "found")
    original_credits = {name.casefold() for name in credits(db, tid)}
    assert not svc.names_set("Hyperbeam", variants)["conflicts"]
    applied = svc.names_set("Hyperbeam", variants, False)
    assert applied["applied"]
    assert credits(db, tid) == {"Hyperbeam"}
    assert credits(db, original) == {"OMNOM"}
    assert svc.prefs_list("dj")[0]["name"] == "Hyperbeam"
    results = svc.people_search("hyper", catalogue=False)["items"]
    assert [p["name"] for p in results] == ["Hyperbeam"]
    assert svc.people_search("OMNOM pres", catalogue=False)["items"][0]["name"] == "Hyperbeam"
    assert (
        svc.affinities_show(old_id)["person_id"]
        == svc.affinities_show(results[0]["person_id"])["person_id"]
    )
    with db.connect() as conn:
        canonical = db.people.find(conn, "Hyperbeam")["id"]
        assert {r[0] for r in conn.execute("SELECT person_id FROM tracklist_curators")} == {
            canonical
        }
        assert conn.execute("SELECT person_id FROM search_target_checks").fetchone()[0] == canonical
        future = db.tracks.upsert(conn, variants[1] + " & Guest", "New")
        punctuated = db.tracks.upsert(conn, "OMNOM pres HYPERBEAM & Guest", "Punctuation")
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM track_observations WHERE artist=?", (variants[0],)
            ).fetchone()[0]
            == 1
        )
    assert credits(db, future) == {"Hyperbeam", "Guest"}
    assert credits(db, punctuated) == {"Hyperbeam", "Guest"}
    assert svc.identity_repair()["credit_changes"] == []
    preview = svc.names_remove("Hyperbeam")
    assert not preview["applied"] and preview["credit_changes"]
    svc.names_remove("Hyperbeam", False)
    assert {name.casefold() for name in credits(db, tid)} == original_credits
    assert svc.names_list()["items"] == []
    assert svc.prefs_list("dj")[0]["name"] == "Hyperbeam"


def test_merge_conflicts_preview_and_atomic_rollback(db):
    svc = service(db)
    with db.connect() as conn:
        db.people.set_pref(conn, "Variant", "dj", "block")
        db.people.set_pref(conn, "Canonical", "dj", "more")
        db.tracks.upsert(conn, "Variant", "Song")
    preview = svc.names_set("Canonical", ["Variant"])
    assert preview["conflicts"]
    with pytest.raises(ValueError, match="different dj settings"):
        svc.names_set("Canonical", ["Variant"], False)
    assert svc.names_list()["items"] == []
    assert {p["name"]: p["preference"] for p in svc.prefs_list()} == {
        "Variant": "block",
        "Canonical": "more",
    }


def test_protection_boundaries_brackets_and_overlap():
    assert safe_split_artists("NotTruth x Lies & Guest", duos=["Truth x Lies"]) == [
        "NotTruth",
        "Lies",
        "Guest",
    ]


def test_kept_names_correct_title_derived_lineups_and_merge_existing_rules(db):
    from crate_digger.models.tracklist import Tracklist

    svc = service(db)
    with db.connect() as conn:
        db.tracklists.save(
            conn,
            Tracklist(
                source="1001tracklists",
                url="https://test/duo",
                title="Truth x Lies @ Home",
                entries=[],
                curators=["Truth", "Lies"],
            ),
        )
    assert len(svc.names_set("Truth x Lies")["curator_changes"]) == 1
    svc.names_set("Truth x Lies", dry_run=False)
    with db.read() as conn:
        assert [
            r[0]
            for r in conn.execute(
                "SELECT p.name FROM tracklist_curators c JOIN people p ON p.id=c.person_id"
            )
        ] == ["Truth x Lies"]
    svc.names_set("Old spelling", ["Other spelling"], False)
    svc.names_set("New spelling", ["Old spelling"], False)
    assert next(r for r in svc.names_list()["items"] if r["name"] == "New spelling")[
        "variants"
    ] == ["Old spelling", "Other spelling"]


def test_merge_adjustment_conflict_is_not_lost(db):
    svc = service(db)
    with db.connect() as conn:
        one = db.people.get_or_create(conn, "One")
        two = db.people.get_or_create(conn, "Two")
        conn.execute(
            "INSERT INTO artist_adjustments VALUES (?, 'producer', '0.2', 'today')", (one,)
        )
        conn.execute(
            "INSERT INTO artist_adjustments VALUES (?, 'producer', '-0.2', 'today')", (two,)
        )
    assert svc.names_set("One", ["Two"])["conflicts"]
    with pytest.raises(ValueError, match="different producer settings"):
        svc.names_set("One", ["Two"], False)
    with db.read() as conn:
        assert conn.execute("SELECT COUNT(*) FROM artist_adjustments").fetchone()[0] == 2
    assert parse_credits("OMNOM (Hyperbeam) & Guest", "Song", ["OMNOM (Hyperbeam)"]) == [
        ("OMNOM (Hyperbeam)", "artist"),
        ("Guest", "artist"),
    ]
    assert parse_credits("Truth x Lies & Guest", "Song", ["Truth", "Truth x Lies"]) == [
        ("Truth x Lies", "artist"),
        ("Guest", "artist"),
    ]


def test_names_api_is_authenticated_and_previews_before_save(db):
    svc = service(db)
    with TestClient(create_app(svc, token="fixture")) as client:
        assert client.get("/api/names").status_code == 401
        headers = {"Authorization": "Bearer fixture"}
        response = client.put("/api/names", json={"name": "Truth x Lies"}, headers=headers)
        assert response.status_code == 200 and not response.json()["applied"]
        assert svc.names_list()["items"] == []
        assert client.put(
            "/api/names", json={"name": "Truth x Lies", "dry_run": False}, headers=headers
        ).json()["applied"]


def test_config_composites_move_to_database_once_and_remain_editable(db, tmp_path):
    svc = service(db)
    svc.names_set("Hyperbeam", ["OMNOM (Hyperbeam)"], False)
    with db.connect() as conn:
        tid = db.tracks.upsert(conn, "Truth x Lies", "Song")
        db.reviews.set(conn, tid, "up")
        history = [tuple(row) for row in conn.execute("SELECT * FROM review_history")]
    path = tmp_path / "config.yaml"
    raw = {
        "database": {"path": str(db.path)},
        "library": {
            "preserved_duos": ["Truth x Lies", "truth X lies", "OMNOM (Hyperbeam)"],
            "ignored_genres": ["Custom genre"],
        },
        "api": {"port": 8123},
    }
    path.write_text(yaml.safe_dump(raw))
    loaded = load_config(path)
    assert "preserved_duos" not in loaded.library.model_dump()
    migrated = Services(loaded)
    assert migrated.names_list()["items"] == [
        {"name": "Hyperbeam", "variants": ["OMNOM (Hyperbeam)"]},
        {"name": "Truth x Lies", "variants": []},
    ]
    assert yaml.safe_load(path.read_text()) == {
        **raw,
        "library": {"ignored_genres": ["Custom genre"]},
    }
    backups = list((db.path.parent / "backups").glob("config.yaml.before-artists-*"))
    assert len(backups) == 1 and yaml.safe_load(backups[0].read_text()) == raw
    with db.connect() as conn:
        assert db.tracks.upsert(conn, "Truth x Lies", "Song") == tid
        assert [tuple(row) for row in conn.execute("SELECT * FROM review_history")] == history
    assert credits(db, tid) == {"Truth x Lies"}
    migrated.names_remove("Truth x Lies", False)
    restarted = Services(load_config(path))
    assert restarted.names_list()["items"] == [
        {"name": "Hyperbeam", "variants": ["OMNOM (Hyperbeam)"]}
    ]
    assert len(list((db.path.parent / "backups").iterdir())) == 2


def test_config_composite_import_is_read_only_until_normal_startup(db, tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text(
        yaml.safe_dump(
            {"database": {"path": str(db.path)}, "library": {"preserved_duos": ["Truth x Lies"]}}
        )
    )
    before = path.read_bytes(), db.path.read_bytes()
    readonly = Services(load_config(path), migrate=False)
    assert readonly.names_list()["items"] == []
    assert (path.read_bytes(), db.path.read_bytes()) == before
    assert not (db.path.parent / "backups").exists()


def test_config_composite_import_retries_after_file_failure(db, tmp_path, monkeypatch):
    from crate_digger.app import connections

    path = tmp_path / "config.yaml"
    path.write_text(
        yaml.safe_dump(
            {"database": {"path": str(db.path)}, "library": {"preserved_duos": ["Truth x Lies"]}}
        )
    )
    before = path.read_bytes()
    with monkeypatch.context() as patch:

        def fail(*args):
            raise OSError("Read-only config")

        patch.setattr(connections, "_atomic_write", fail)
        with pytest.raises(OSError, match="Read-only config"):
            Services(load_config(path))
    assert path.read_bytes() == before
    restarted = Services(load_config(path))
    assert restarted.names_list()["items"] == [{"name": "Truth x Lies", "variants": []}]
    assert "preserved_duos" not in yaml.safe_load(path.read_text())["library"]


def test_composite_rule_changes_do_not_duplicate_recordings_and_apply_to_manual_sets(db):
    svc = service(db)
    with db.connect() as conn:
        tid = db.tracks.upsert(conn, "Truth x Lies", "Song")
    svc.names_set("Truth x Lies", dry_run=False)
    with db.connect() as conn:
        assert db.tracks.upsert(conn, "Truth x Lies", "Song") == tid

    result = svc.tracklists_add(text="Truth x Lies - Song", title="Truth x Lies @ Home")
    with db.read() as conn:
        assert [
            row[0]
            for row in conn.execute(
                "SELECT p.name FROM tracklist_curators c JOIN people p ON p.id=c.person_id WHERE c.tracklist_id=?",
                (result["tracklist_id"],),
            )
        ] == ["Truth x Lies"]
    svc.names_remove("Truth x Lies", False)
    with db.connect() as conn:
        assert db.tracks.upsert(conn, "Truth x Lies", "Song") == tid


def test_remove_one_variant_reparses_credits_and_keeps_shared_history(db):
    svc = service(db)
    with db.connect() as conn:
        first = db.tracks.upsert(conn, "Variant One", "First")
        second = db.tracks.upsert(conn, "Variant Two", "Second")
        db.people.set_pref(conn, "Variant One", "dj", "more")
        pid = db.people.find(conn, "Variant One")["id"]
        db.people.record_search_target_check(conn, pid, "1001tracklists", "found")
        db.reviews.set(conn, first, "up")
        db.reviews.refresh_taste(conn)
    svc.names_set("Main Artist", ["Variant One", "Variant Two"], False)
    with db.read() as conn:
        history = [tuple(row) for row in conn.execute("SELECT * FROM review_history")]
        snapshot = db.settings.get(conn, "affinity_collection_snapshot")
        checks = [tuple(row) for row in conn.execute("SELECT * FROM search_target_checks")]
    before = db.path.read_bytes()
    preview = svc.names_remove("Main Artist", variant="Variant One")
    assert db.path.read_bytes() == before
    assert preview["variant"] == "Variant One"
    assert [row["track_id"] for row in preview["credit_changes"]] == [first]
    result = svc.names_remove("Main Artist", False, "Variant One")
    assert credits(db, first) == {"Variant One"}
    assert credits(db, second) == {"Main Artist"}
    assert svc.names_list()["items"] == [{"name": "Main Artist", "variants": ["Variant Two"]}]
    assert svc.prefs_list("dj")[0]["name"] == "Main Artist"
    with sqlite3.connect(result["backup"]) as backup:
        assert (
            "Variant One"
            in backup.execute(
                "SELECT value FROM settings WHERE key='artist_name_rules'"
            ).fetchone()[0]
        )
    with db.connect() as conn:
        assert [tuple(row) for row in conn.execute("SELECT * FROM review_history")] == history
        assert db.settings.get(conn, "affinity_collection_snapshot") == snapshot
        assert [tuple(row) for row in conn.execute("SELECT * FROM search_target_checks")] == checks
        future = db.tracks.upsert(conn, "Variant One", "Future")
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    assert credits(db, future) == {"Variant One"}
    restarted = service(db)
    assert restarted.names_remove("Main Artist", variant="Variant One")["credit_changes"] == []
    assert (
        restarted.names_remove("Missing Artist", False, "Missing Variant")["credit_changes"] == []
    )
    assert restarted.names_list()["items"] == [{"name": "Main Artist", "variants": ["Variant Two"]}]


def test_variant_removal_api_and_cli_share_the_preview_contract(db, tmp_path):
    import json

    from typer.testing import CliRunner

    from crate_digger.interfaces.cli.commands import app

    svc = service(db)
    svc.names_set("Main Artist", ["Variant One", "Variant Two"], False)
    headers = {"Authorization": "Bearer fixture"}
    with TestClient(create_app(svc, token="fixture")) as client:
        params = {"name": "Main Artist", "variant": "Variant One"}
        preview = client.delete("/api/names", params=params, headers=headers)
        assert preview.status_code == 200
        assert preview.json()["variant"] == "Variant One" and not preview.json()["applied"]
        assert svc.names_list()["items"][0]["variants"] == ["Variant One", "Variant Two"]
        assert client.delete(
            "/api/names", params=params | {"dry_run": "false"}, headers=headers
        ).json()["applied"]
    (tmp_path / "config.yaml").write_text(yaml.safe_dump({"database": {"path": str(db.path)}}))
    args = ["names", "remove", "Main Artist", "--variant", "Variant Two", "--json"]
    preview = CliRunner().invoke(app, [*args, "--dry-run"])
    assert preview.exit_code == 0, preview.stdout
    assert not json.loads(preview.stdout)["applied"]
    assert svc.names_list()["items"][0]["variants"] == ["Variant Two"]
    applied = CliRunner().invoke(app, args)
    assert applied.exit_code == 0, applied.stdout
    assert json.loads(applied.stdout)["applied"]
    assert svc.names_list()["items"] == [{"name": "Main Artist", "variants": []}]
