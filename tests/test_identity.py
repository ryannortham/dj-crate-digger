import json
import sqlite3

import pytest
from conftest import FakeApi, add_set, judge, legacy_track, own, track_id, tracklist

from crate_digger.app.config import AppConfig
from crate_digger.app.services import Services
from crate_digger.db.identity import TrackIdentity
from crate_digger.db.repair import repair
from crate_digger.db.source_identity import canonical_url
from crate_digger.db.tracks import parse_credits
from crate_digger.discovery.search_plan import good_new_finds, plan_searches
from crate_digger.discovery.source import FetchConfig
from crate_digger.ranking.cards import evidence_card
from crate_digger.ranking.scorer import Ranker


def services(db):
    config = AppConfig()
    config.database.path = db.path
    return Services(config)


def duplicate(db, artist, title):
    # Legacy keys can distinguish variants now recognised as one recording.
    with db.connect() as conn:
        tid = legacy_track(conn, artist, title)
        db.tracks.observe(conn, tid, "legacy", artist, title)
    return tid


@pytest.mark.parametrize(
    "version",
    [
        "One Remix",
        "Two Remix",
        "VIP",
        "Acappella",
        "Instrumental",
        "Live",
        "Radio Edit",
        "Club Mix",
        "Unreleased",
    ],
)
def test_exact_keys_preserve_versions_and_raw_inputs(db, version):
    with db.connect() as conn:
        original = db.tracks.upsert(conn, "Artist", "Song")
        other = db.tracks.upsert(conn, "Artist", f"Song ({version})")
        assert original != other
        assert TrackIdentity.load(conn).members(original) == [original]
        assert (
            conn.execute(
                "SELECT title FROM track_observations WHERE track_id = ?", (other,)
            ).fetchone()[0]
            == f"Song ({version})"
        )


def test_legacy_aliases_share_reviews_evidence_and_keep_history(db):
    first = add_set(db, "u1", ["DJ"], ["Artist - Song", "Owned - Tune"])
    tid = track_id(db, "Artist - Song")
    alias = duplicate(db, "Artist", "Song (Extended Mix)")
    own(db, "Owned - Tune")
    with db.connect() as conn:
        conn.execute("INSERT INTO tracklist_tracks VALUES (?, 3, ?, '12:30')", (first, alias))
        db.reviews.set(conn, alias, "up")
        crate = db.crates.save(
            conn,
            "Old crate",
            "regular",
            {},
            [{"track_id": alias, "exploration": False}, {"track_id": tid, "exploration": False}],
        )
        snapshot = [tuple(r) for r in conn.execute("SELECT * FROM crate_tracks")]
        history = [tuple(r) for r in conn.execute("SELECT * FROM review_history")]
    svc = services(db)
    corpus = Ranker(db).corpus
    assert tid not in corpus.candidates() and alias not in corpus.candidates()
    assert corpus.facts(tid)["sets"] == 1
    assert len(corpus.co_played(tid)) == 1
    assert Ranker(db).labelled() == [(tid, 1.0, 1.0)]
    assert [i["verdict"] for i in svc.crates_show(crate)["items"]] == ["up", "up"]
    with db.connect() as conn:
        assert good_new_finds(conn, db.settings.taste(conn), "1001tracklists") == {first: 1}
        repair(conn, db, apply=True)
        assert [tuple(r) for r in conn.execute("SELECT * FROM crate_tracks")] == snapshot
        assert [tuple(r) for r in conn.execute("SELECT * FROM review_history")] == history
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    svc.tracks_review(tid, "down")
    assert [i["verdict"] for i in svc.crates_show(crate)["items"]] == ["down", "down"]
    svc.tracks_review(alias, "clear")
    assert Ranker(db).corpus.candidates() == [tid]


def test_review_conflicts_are_visible_and_not_learned(db):
    add_set(db, "u", ["DJ"], ["Artist - Song"])
    tid = track_id(db, "Artist - Song")
    alias = duplicate(db, "Artist", "Song (Extended Mix)")
    with db.connect() as conn:
        db.reviews.set(conn, tid, "up")
        db.reviews.set(conn, alias, "down")
        db.reviews.refresh_taste(conn)
        assert repair(conn, db)["review_conflicts"]
        assert not good_new_finds(conn, db.settings.taste(conn), "1001tracklists")
    ranker = Ranker(db)
    assert ranker.labelled() == [] and ranker.corpus.candidates() == []
    assert "Artist - Song" not in ranker.taste(None)
    assert ranker.queue()["notes"]
    services(db).tracks_review(alias, "up")
    assert Ranker(db).labelled() == [(tid, 1.0, 1.0)]


def test_ambiguous_artist_bridge_stays_separate():
    tracks = {
        i: dict(artist=a, title="Song", owned=i == 1)
        for i, a in enumerate(["Alpha", "Alpha & Bravo", "Bravo"], 1)
    }
    identity = TrackIdentity(tracks)
    assert identity.ambiguous == [[1, 2, 3]]
    assert identity.groups == {1: [1], 2: [2], 3: [3]}
    assert identity.owned == {1: 1}


def test_owned_alias_is_not_a_good_find_and_remixer_is_a_search_target(db):
    add_set(db, "u", ["DJ"], ["Artist feat. Singer - Song (Remixer Remix)"])
    tid = track_id(db, "Artist feat. Singer - Song (Remixer Remix)")
    own(db, "Artist - Song (Remixer Extended Remix)")
    with db.connect() as conn:
        db.reviews.set(conn, tid, "up")
        assert not good_new_finds(conn, db.settings.taste(conn), "1001tracklists")
        planned = plan_searches(conn, FetchConfig(), db.settings.taste(conn), 20, "1001tracklists")
    assert next(p for p in planned if p["name"] == "Remixer")["collection"] > 0


@pytest.mark.parametrize(
    ("artist", "owned_title", "source_artist", "source_title", "different_title"),
    [
        (
            "The Chemical Brothers",
            "Galvanize (Chris Lake Extended Mix)",
            "The Chemical Brothers",
            "Galvanize (Chris Lake Remix)",
            "Galvanize (Other Remix)",
        ),
        (
            "Disclosure",
            "You & Me (Flume Remix) (Westend X Local Singles Edit)",
            "Disclosure ft. Eliza Doolittle",
            "You & Me (Flume Remix / Westend & Local Singles Edit)",
            "You & Me (Flume Remix / YDG Flip)",
        ),
    ],
)
def test_owned_version_spellings_leave_queue_without_rewriting_crates(
    db, artist, owned_title, source_artist, source_title, different_title
):
    add_set(db, "u", ["DJ"], [f"{source_artist} - {source_title}"])
    tid = track_id(db, f"{source_artist} - {source_title}")
    with db.connect() as conn:
        crate = db.crates.save(
            conn, "Before sync", "regular", {}, [{"track_id": tid, "exploration": False}]
        )
        snapshot = [tuple(r) for r in conn.execute("SELECT * FROM crate_tracks")]
    owned_id = duplicate(db, artist, owned_title)
    with db.connect() as conn:
        conn.execute("UPDATE tracks SET owned = 1 WHERE id = ?", (owned_id,))
    add_set(db, "v", ["DJ"], [f"{source_artist} - {different_title}"])
    different = track_id(db, f"{source_artist} - {different_title}")
    ranker = Ranker(db, judge(db, FakeApi()))
    assert tid != owned_id
    assert ranker.corpus.owned(tid)
    assert [item["track_id"] for item in ranker.queue()["items"]] == [different]
    assert services(db).crates_show(crate)["items"][0]["owned"] is True
    with db.connect() as conn:
        assert [tuple(r) for r in conn.execute("SELECT * FROM crate_tracks")] == snapshot


@pytest.mark.parametrize("version", ["Club Mix", "Radio Mix", "VIP Mix", "Dub Mix"])
def test_generic_mix_labels_do_not_match_remixes(db, version):
    original = duplicate(db, "Artist", f"Song ({version})")
    remix = duplicate(db, "Artist", f"Song ({version.replace('Mix', 'Remix')})")
    with db.connect() as conn:
        assert TrackIdentity.load(conn).members(original) == [original]
        assert TrackIdentity.load(conn).members(remix) == [remix]


def test_url_identity_preserves_editions_and_observations(db):
    base = "https://www.1001tracklists.com/tracklist/abc/set.html"
    first = tracklist(base + "?utm_source=one#cue", ["DJ"], ["Artist - Song"])
    first.entries[0].cue = "1:00"
    second = tracklist(base + "/?utm_source=two", ["Other DJ"], ["Artist - Song (Extended Mix)"])
    with db.connect() as conn:
        one = db.tracklists.save(conn, first)
        two = db.tracklists.save(conn, second)
        assert one == two
        payloads = [
            json.loads(r[0]) for r in conn.execute("SELECT payload FROM tracklist_observations")
        ]
        assert any(p.get("entries", [{}])[0].get("cue") == "1:00" for p in payloads)
        assert db.tracklists.known_urls(conn, "1001tracklists") == {base}
        assert (
            db.tracklists.save(conn, tracklist(base + "?edition=2", ["DJ"], ["Artist - Song"]))
            != one
        )
    assert canonical_url("other", "https://x/?edition=1#part") == "https://x/?edition=1#part"
    assert canonical_url("1001tracklists", base + "?edition=1&utm_source=x") == base + "?edition=1"


def test_legacy_source_duplicates_count_once_and_repair_keeps_cues(db):
    base = "https://www.1001tracklists.com/tracklist/abc/set.html"
    first = add_set(db, base, ["DJ"], ["Artist - Song"])
    tid = track_id(db, "Artist - Song")
    with db.connect() as conn:
        alias = conn.execute(
            "INSERT INTO tracklists(source,url,title,recorded_at,fetched_at) VALUES ('1001tracklists',?, 'Copy', '2026-10-01', 'x')",
            (base + "?utm_source=x",),
        ).lastrowid
        conn.execute("INSERT INTO tracklist_tracks VALUES (?,1,?,'2:00')", (alias, tid))
        db.reviews.set(conn, tid, "up")
        before = [tuple(r) for r in conn.execute("SELECT * FROM tracklist_tracks")]
        assert repair(conn, db)["equivalent_tracklists"] == [[first, alias]]
        assert good_new_finds(conn, db.settings.taste(conn), "1001tracklists") == {first: 1}
        repair(conn, db, apply=True)
        assert [tuple(r) for r in conn.execute("SELECT * FROM tracklist_tracks")] == before
    assert Ranker(db).corpus.facts(tid)["sets"] == 1


def test_credit_repair_preview_backup_idempotence_and_preferences(db):
    tid = duplicate(db, "Artist", "Song (Odd Mob Extended Remix)")
    with db.connect() as conn:
        old = db.people.get_or_create(conn, "Odd Mob Extended")
        conn.execute("INSERT INTO track_credits VALUES (?, ?, 'remix')", (tid, old))
        db.people.set_pref(conn, "Odd Mob Extended", "producer", "block")
        db.people.set_pref(conn, "Odd Mob Extended", "dj", "more")
    svc = services(db)
    before = db.path.read_bytes()
    preview = svc.identity_repair()
    assert preview["credit_changes"] and preview["preference_moves"]
    assert db.path.read_bytes() == before
    applied = svc.identity_repair(False)
    with sqlite3.connect(applied["backup"]) as backup:
        assert (
            backup.execute(
                "SELECT COUNT(*) FROM person_prefs WHERE person_id = ?", (old,)
            ).fetchone()[0]
            == 2
        )
    assert svc.identity_repair()["key_changes"] == 0
    assert svc.identity_repair()["credit_changes"] == []
    assert svc.identity_repair()["preference_moves"] == []
    with db.connect() as conn:
        prefs = db.people.prefs(conn)
        assert {(p["name"], p["role"], p["preference"]) for p in prefs} == {
            ("Odd Mob", "producer", "block"),
            ("Odd Mob Extended", "dj", "more"),
        }
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert ("Odd Mob", "remix") in parse_credits("Artist", "Song (Odd Mob Extended Remix)")
    assert parse_credits("Odd Mob & OMNOM (Hyperbeam)", "Song") == [
        ("Odd Mob", "artist"),
        ("OMNOM", "artist"),
        ("Hyperbeam", "artist"),
    ]


def test_preference_conflict_aborts_all_repairs(db):
    tid = duplicate(db, "Artist", "Song (Odd Mob Extended Remix)")
    with db.connect() as conn:
        old = db.people.get_or_create(conn, "Odd Mob Extended")
        conn.execute("INSERT INTO track_credits VALUES (?, ?, 'remix')", (tid, old))
        db.people.set_pref(conn, "Odd Mob Extended", "producer", "block")
        db.people.set_pref(conn, "Odd Mob", "producer", "more")
    svc = services(db)
    assert svc.identity_repair()["preference_conflicts"]
    with pytest.raises(ValueError, match="conflicts"):
        svc.identity_repair(False)
    assert svc.identity_repair()["credit_changes"]


def test_unrelated_evidence_card_survives_repair(db):
    add_set(db, "u", ["DJ"], ["Artist - Song"])
    tid = track_id(db, "Artist - Song")
    before = evidence_card(Ranker(db).corpus, tid)
    services(db).identity_repair(False)
    assert evidence_card(Ranker(db).corpus, tid) == before


def test_credit_qualifiers_unicode_and_preserved_duos():
    assert parse_credits("Genesi (Ita)", "Song") == [("Genesi", "artist")]
    assert parse_credits("aMo (um)", "Song") == [("aMo (um)", "artist")]
    assert parse_credits("Chase & Status", "Song", ["Chase & Status"]) == [
        ("Chase & Status", "artist")
    ]
    assert parse_credits("Artist", "Song (Drum & Bass Extended Edit)") == [("Artist", "artist")]


def test_unicode_credit_repair_is_idempotent(db):
    tid = duplicate(db, "MPH & Æ (US)", "Song")
    svc = services(db)
    svc.identity_repair(False)
    assert svc.identity_repair()["credit_changes"] == []
    with db.connect() as conn:
        assert {c["name"] for c in db.tracks.credits(conn, tid)} == {"MPH", "Æ"}


def test_distinct_feed_editions_are_not_overwritten(db):
    one = tracklist("https://x/?edition=1", ["DJ"], ["Artist - Song"])
    one.kind, one.feed = "chart", "weekly"
    two = tracklist("https://x/?edition=2", ["DJ"], ["Artist - Song"], title="Chart 2026-10-08")
    two.kind, two.feed = "chart", "weekly"
    with db.connect() as conn:
        a, b = db.tracklists.save(conn, one), db.tracklists.save(conn, two)
        assert a != b
    two.url = one.url
    with db.connect() as conn, pytest.raises(ValueError, match="edition"):
        db.tracklists.save(conn, two)
    with db.connect() as conn:
        assert (
            conn.execute("SELECT recorded_at FROM tracklists WHERE id = ?", (a,)).fetchone()[0]
            == one.recorded_at
        )


def test_preview_does_not_migrate_old_database(db):
    from typer.testing import CliRunner

    from crate_digger.db import Database
    from crate_digger.db.migrations import MIGRATIONS
    from crate_digger.interfaces.cli.commands import app

    old = Database(db.path.with_name("old.db"))
    with old.connect() as conn:
        for script in MIGRATIONS[:9]:
            conn.executescript(script)
        conn.execute("PRAGMA user_version = 9")
        legacy_track(conn, "Artist", "Song")
    config = old.path.with_suffix(".yaml")
    config.write_text(f"database:\n  path: {old.path}\n")
    before = old.path.read_bytes()
    result = CliRunner().invoke(
        app, ["--config", str(config), "identity", "repair", "--dry-run", "--json"]
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["key_changes"] == 1
    assert old.path.read_bytes() == before
    with old.connect() as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 9
        assert conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 0


def test_unchanged_credit_order_keeps_cached_card(db):
    add_set(db, "u", ["DJ"], ["Remixer - First", "Artist - Song (Remixer Remix)"])
    tid = track_id(db, "Artist - Song (Remixer Remix)")
    card = evidence_card(Ranker(db).corpus, tid)
    assert "Credits: Artist (artist); Remixer (remix)" in card
    services(db).identity_repair(False)
    assert evidence_card(Ranker(db).corpus, tid) == card
