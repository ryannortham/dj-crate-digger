from __future__ import annotations

import json
from datetime import date

from conftest import FakeApi, add_set, judge, own, review, track_id

from crate_digger.collection.source import CollectionRead
from crate_digger.db import Database, listening
from crate_digger.db.migrations import MIGRATIONS
from crate_digger.db.settings import TasteSettings
from crate_digger.integrations.rekordbox.library import history_entry
from crate_digger.models.owned import ListeningEntry
from crate_digger.ranking.corpus import Corpus
from crate_digger.ranking.scorer import Model, Ranker
from crate_digger.ranking.taste import capture, load, profile


def activate(db):
    with db.connect() as conn:
        db.settings.set_taste(conn, "taste_model", "activity")
        db.reviews.refresh_taste(conn)


def save_history(db, entries):
    with db.connect() as conn:
        ids = {str(t): t for t in {int(e.source_track_id) for e in entries}}
        for t in ids.values():
            conn.execute(
                "INSERT OR IGNORE INTO owned_copies (track_id,collection,synced_at) VALUES (?, 'test', 'now')",
                (t,),
            )
        return listening.observe(conn, "test", CollectionRead([], "test", entries, "library"), ids)


def entry(t, session, day):
    return ListeningEntry(f"{session}-{t}", session, str(t), 1, day, day, "session_day")


def test_migration_preserves_broad_blocks_and_scoped_roles(db, tmp_path):
    old = Database(tmp_path / "old.db")
    with old.connect() as conn:
        for n, sql in enumerate(MIGRATIONS[:16], 1):
            conn.executescript(sql + f"; PRAGMA user_version={n};")
        p = old.people.get_or_create(conn, "Dom Dolla")
        conn.execute("INSERT INTO person_prefs VALUES (?, 'producer','block','then')", (p,))
    old.migrate()
    own(old, "Other - Song (Dom Dolla Remix)")
    t = track_id(old, "Other - Song (Dom Dolla Remix)")
    with old.connect() as conn:
        assert old.people.prefs(conn)[0]["scope"] == "all_credits"
    assert Ranker(old).corpus.producer(t)[0]
    with old.connect() as conn:
        old.people.set_pref(conn, "Dom Dolla", "producer", "block")
    assert not Ranker(old).corpus.producer(t)[0]


def test_dom_dolla_roles_and_assessed_exclusion(db):
    add_set(
        db,
        "set",
        ["Dom Dolla"],
        ["Dom Dolla - Original", "Other - Song (Dom Dolla Remix)", "Third - Selected"],
    )
    original = track_id(db, "Dom Dolla - Original")
    remix = track_id(db, "Other - Song (Dom Dolla Remix)")
    selected = track_id(db, "Third - Selected")
    with db.connect() as conn:
        db.people.set_pref(conn, "Dom Dolla", "producer", "less")
        db.people.set_pref(conn, "Dom Dolla", "remixer", "more")
        db.people.set_pref(conn, "Dom Dolla", "dj", "favourite")
    ranker = Ranker(db)
    assert ranker.score(original).contributions["producer_preferences"] < 0
    assert ranker.score(remix).contributions["producer_preferences"] == 0
    assert ranker.score(remix).contributions["remixer_preferences"] > 0
    assert ranker.score(selected).contributions["producer_preferences"] == 0
    assert ranker.score(selected).contributions["dj_preferences"] > 0
    for t, verdict in [(original, "down"), (remix, "up"), (selected, "dismiss")]:
        with db.connect() as conn:
            db.reviews.set(conn, t, verdict)
    assert Ranker(db).corpus.candidates() == []


def test_history_is_idempotent_retains_withdrawals_and_unavailability(db):
    own(db, "A - One")
    t = track_id(db, "A - One")
    e = entry(t, "s", "2024-01-01")
    assert save_history(db, [e])["matched"] == 1
    save_history(db, [e])
    with db.connect() as conn:
        assert conn.execute("SELECT count(*) FROM listening_entries").fetchone()[0] == 1
        listening.observe(conn, "test", CollectionRead([], "xml"), {})
        assert conn.execute("SELECT active FROM listening_entries").fetchone()[0] == 1
    save_history(db, [])
    with db.connect() as conn:
        assert conn.execute("SELECT active FROM listening_entries").fetchone()[0] == 0


def test_history_date_is_session_evidence_not_row_time():
    row = dict(
        ID="e",
        HistoryID="s",
        ContentID="t",
        TrackNo=1,
        DateCreated="2024-01-01 22:00:00",
        Name="HISTORY 2024-01-01",
    )
    assert history_entry(row).played_on == "2024-01-01"
    assert history_entry(row | {"Name": "Imported elsewhere"}).played_on is None
    assert history_entry(row | {"DateCreated": "bad"}).played_on is None


def test_activity_rolloff_without_calendar_expiry_and_no_double_counting(db):
    own(db, "Old - Song", "New - Song")
    old, new = (track_id(db, name) for name in ("Old - Song", "New - Song"))
    save_history(db, [entry(old, "s1", "2020-01-01"), entry(new, "s2", "2026-01-01")])
    with db.connect() as conn:
        conn.execute("UPDATE tracks SET play_count=1 WHERE owned=1")
        settings = TasteSettings(taste_model="activity")
        raw = capture(conn, Corpus(conn, settings, date(2026, 1, 1)))
        later = capture(conn, Corpus(conn, settings, date(2036, 1, 1)))
    assert profile(raw, settings) == profile(later, settings)
    rows = {r["track_id"]: r for r in profile(raw, settings)["recordings"]}
    assert rows[new]["activity"]["listening_support"] > rows[old]["activity"]["listening_support"]
    assert rows[old]["activity"]["lifetime_plays"] == 1
    assert rows[old]["activity"]["undated_plays"] == 0
    shifted = json.loads(json.dumps(raw))
    shifted["history"][0]["raw_date"] = shifted["history"][0]["played_on"] = "2025-12-31"
    assert [r["activity"] for r in profile(shifted, settings)["recordings"]] == [
        r["activity"] for r in profile(raw, settings)["recordings"]
    ]
    save_history(
        db,
        [
            *map(
                lambda r: ListeningEntry(
                    **{
                        k: r[k]
                        for k in (
                            "entry_id",
                            "session_id",
                            "position",
                            "raw_date",
                            "played_on",
                            "date_precision",
                        )
                    },
                    source_track_id=str(r["track_id"]),
                ),
                raw["history"],
            ),
            entry(old, "s3", "2026-02-01"),
        ],
    )
    with db.connect() as conn:
        updated = profile(capture(conn, Corpus(conn, settings)), settings)
    rows = {r["track_id"]: r for r in updated["recordings"]}
    assert rows[old]["activity"]["listening_support"] > rows[new]["activity"]["listening_support"]


def test_full_collection_roles_ratings_and_frozen_exclusion(db):
    own(db, *[f"Artist {i} - Song {i}" for i in range(40)], "Original - Track (Remixer Remix)")
    target = track_id(db, "Original - Track (Remixer Remix)")
    review(db, "Original - Track (Remixer Remix)", "up")
    activate(db)
    with db.connect() as conn:
        raw = load(conn)
        db.reviews.clear(conn, target)
        assert load(conn) == raw
    ranker = Ranker(db)
    rendered = json.loads(ranker.taste(target).split("\n", 1)[1])
    assert rendered["coverage"]["recordings"] == 40
    assert "Remixer" not in {r[0] for r in rendered["role_evidence"]}
    all_rows = profile(raw, ranker.settings)
    assert all_rows["coverage"]["recordings"] == 41
    assert any(r["name"] == "Remixer" and r["role"] == "remixer" for r in all_rows["role_evidence"])
    assert not any(r["name"] == "Original" for r in all_rows["role_evidence"])


def test_unknown_fit_stays_eligible_with_batched_independent_questions(db):
    add_set(db, "set", ["Selector"], ["New - One", "New - Two"])
    activate(db)
    api = FakeApi(refuse=True)
    ranker = Ranker(db, judge(db, api))
    ids = ranker.corpus.candidates()
    answers = ranker.judgements(ids)
    assert len(api.requests) == 1
    assert all(a["fit"] is None for a in answers.values())
    assert all(ranker.score(t, answers[t]).excluded is None for t in ids)
    assert all(len(r["questions"]) == len(ids) for r in api.requests)


def test_new_context_invalidates_old_model_without_deleting_it(db):
    with db.connect() as conn:
        db.settings.put(conn, "model", Model(weights={"fit": 8.0}).as_dict())
    activate(db)
    assert Ranker(db).model.weights["fit"] == 1
    with db.connect() as conn:
        assert db.settings.get(conn, "model")["weights"]["fit"] == 8


def test_default_keeps_live_model_opt_in(db):
    assert Ranker(db).settings.taste_model == "legacy"
    with db.connect() as conn:
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


def test_single_session_repeats_do_not_inflate_role_support(db):
    own(db, "Oneoff - One", "Regular - Two")
    one, regular = (track_id(db, s) for s in ("Oneoff - One", "Regular - Two"))
    entries = [
        ListeningEntry(f"repeat-{i}", "s3", str(one), i, "2026-01-03", "2026-01-03", "session_day")
        for i in range(50)
    ]
    entries += [entry(regular, "s1", "2026-01-01"), entry(regular, "s2", "2026-01-02")]
    save_history(db, entries)
    with db.connect() as conn:
        settings = TasteSettings(taste_model="activity")
        data = profile(capture(conn, Corpus(conn, settings)), settings)
    people = {r["name"]: r for r in data["role_evidence"]}
    assert people["Regular"]["listening_support"] > people["Oneoff"]["listening_support"]
    assert people["Oneoff"]["listening_sessions"] == 1


def test_bulk_addition_cohort_does_not_multiply_support(db):
    own(db, "Older - One", *[f"Newer - Track {i}" for i in range(20)])
    with db.connect() as conn:
        conn.execute("UPDATE tracks SET date_added='2020-01-01' WHERE artist='Older'")
        conn.execute("UPDATE tracks SET date_added='2026-01-01' WHERE artist='Newer'")
        settings = TasteSettings(taste_model="activity")
        data = profile(capture(conn, Corpus(conn, settings)), settings)
    people = {r["name"]: r for r in data["role_evidence"]}
    assert people["Newer"]["acquisition_support"] <= 1.000001
    assert people["Newer"]["acquisition_support"] > people["Older"]["acquisition_support"]


def test_unknown_version_does_not_inherit_original_preference(db):
    own(db, "Original - Song (Remix)")
    t = track_id(db, "Original - Song (Remix)")
    with db.connect() as conn:
        db.people.set_pref(conn, "Original", "producer", "block")
    assert not Ranker(db).corpus.producer(t)[0]


def test_selector_evidence_uses_third_party_selections(db):
    own(db, "Selector - Original", "Other - Song (Selector Remix)", "Third - Selected")
    add_set(
        db,
        "set",
        ["Selector"],
        ["Selector - Original", "Other - Song (Selector Remix)", "Third - Selected"],
    )
    with db.connect() as conn:
        settings = TasteSettings(taste_model="activity")
        data = profile(capture(conn, Corpus(conn, settings)), settings)
    rows = {r["title"]: r for r in data["recordings"]}
    assert rows["Original"]["selectors"] == []
    assert rows["Song (Selector Remix)"]["selectors"] == []
    assert rows["Selected"]["selectors"] == ["Selector"]
    role = next(r for r in data["role_evidence"] if r["role"] == "dj")
    assert role["recordings"] == 1


def test_database_retains_structured_remixer_and_source_identity():
    from types import SimpleNamespace

    from crate_digger.integrations.rekordbox.library import _content_to_track

    track = _content_to_track(
        SimpleNamespace(ID=42, ArtistName="Original", Title="Song", RemixerName="Version Maker")
    )
    assert track.source_id == "42"
    assert track.credits == (("Version Maker", "remix"),)


def test_session_day_precision_does_not_invent_same_day_order(db):
    own(db, "A - First", "B - Second")
    a, b = (track_id(db, s) for s in ("A - First", "B - Second"))
    save_history(db, [entry(a, "z", "2026-01-01"), entry(b, "a", "2026-01-01")])
    with db.connect() as conn:
        settings = TasteSettings(taste_model="activity")
        data = profile(capture(conn, Corpus(conn, settings)), settings)
    supports = [r["activity"]["listening_support"] for r in data["recordings"]]
    assert supports[0] == supports[1]


def test_identical_native_sessions_are_preserved_but_copied_libraries_deduplicate(db):
    from crate_digger.ranking.taste import _sessions

    own(db, "A - Song")
    t = track_id(db, "A - Song")
    save_history(db, [entry(t, "one", "2026-01-01"), entry(t, "two", "2026-01-01")])
    with db.connect() as conn:
        raw = capture(conn, Corpus(conn, TasteSettings()))
    assert len(_sessions(raw["history"])) == 2
    copied = [r | {"collection": "other", "library_id": "copy"} for r in raw["history"]]
    assert len(_sessions(raw["history"] + copied)) == 2


def test_compact_context_preserves_every_recording_and_activity(db):
    own(db, *[f"Artist {i} - Recording {i}" for i in range(60)])
    activate(db)
    ranker = Ranker(db)
    wire = json.loads(ranker.taste(None).split("\n", 1)[1])
    full = profile(ranker._activity_snapshot, ranker.settings)
    decoded = [dict(zip(wire["recording_columns"], row, strict=True)) for row in wire["recordings"]]
    assert {r["id"] for r in decoded} == {r["track_id"] for r in full["recordings"]}
    for row, original in zip(decoded, full["recordings"], strict=True):
        assert row["title"] == original["title"]
        assert row["listening_support"] == original["activity"]["listening_support"]
    assert wire["coverage"]["omitted_recordings"] == 0
    assert len(ranker.taste(None)) < len(json.dumps(full)) / 2


def test_batched_detail_and_review_reads_reuse_queue_cache(db):
    add_set(db, "set", ["DJ"], [f"New - Track {i}" for i in range(201)])
    activate(db)
    api = FakeApi()
    online = judge(db, api)
    ranker = Ranker(db, online)
    ids = ranker.corpus.candidates()
    original = ranker.judgements(ids)
    assert len(api.requests) == 2
    assert max(len(r["questions"]) for r in api.requests) <= 200
    assert ranker.judgements([ids[0]])[ids[0]] == original[ids[0]]
    with db.connect() as conn:
        db.reviews.set(conn, ids[0], "up")
    fresh = Ranker(db, online)
    assert fresh.judgements([ids[0]])[ids[0]] == original[ids[0]]
    assert len(api.requests) == 2


def test_activity_successful_find_uses_single_score_and_current_hash(db):
    from crate_digger.app import outcomes
    from crate_digger.ranking.requests import fit_requests

    add_set(db, "set", ["DJ"], ["New - Track"])
    activate(db)
    ranker = Ranker(db, judge(db, FakeApi()))
    ids, text, questions = next(iter(fit_requests(ranker, ranker.corpus.candidates())))
    assert len(questions) == 1
    outcomes.assessments(ranker)
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM successful_finds").fetchone()[0] == 0
        q = questions[0]
        db.judgements.put(
            conn,
            ranker.judge.input_hash(q, text),
            track_id=None,
            model="test",
            question=q.name,
            value=1.0,
        )
    outcomes.assessments(ranker)
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM successful_finds").fetchone()[0] == 1
    assert (
        outcomes.assessment_status(
            ranker,
            {
                "track_id": ids[0],
                "basis": {"input_hash": ranker.judge.input_hash(questions[0], text)},
            },
        )
        == "current_exact_assessment"
    )


def test_review_and_undo_cannot_use_backend_even_with_missing_cache(db, monkeypatch):
    from crate_digger.app.config import AppConfig
    from crate_digger.app.services import Services

    add_set(db, "set", ["DJ"], [f"Artist - Track {i}" for i in range(8)])
    activate(db)
    for i in range(6):
        review(db, f"Artist - Track {i}", "up" if i < 3 else "down")
    s = Services(AppConfig.model_validate({"database": {"path": str(db.path)}}), migrate=False)
    api = FakeApi()

    def get_judge(*, offline=False, **kwargs):
        assert offline, "Review requested an online judge"
        return judge(db, api, offline=True)

    monkeypatch.setattr(s, "judge", get_judge)
    t = track_id(db, "Artist - Track 7")
    for verdict in ("up", "down", "dismiss", "clear"):
        s.tracks_review(t, verdict)
    assert not api.requests


def test_recommendation_predicate_keeps_full_evidence_without_adequacy_gate(db):
    from crate_digger.ranking.cards import assessment_card
    from crate_digger.ranking.requests import fit_requests

    own(db, "Original - Owned (Remixer Remix)")
    add_set(db, "set", ["Selector"], ["New - Track", "Original - Owned (Remixer Remix)"])
    activate(db)
    with db.connect() as conn:
        db.settings.set_taste(conn, "fit_evidence_threshold", 1.0)
    api = FakeApi(fit=1)
    ranker = Ranker(db, judge(db, api))
    ids = ranker.corpus.candidates()
    targets, text, questions = next(iter(fit_requests(ranker, ids)))
    assert len(questions) == len(targets) == 1
    assert text.startswith(ranker.taste(None))
    assert text.split("\n\nCandidate evidence:\n", 1)[1] == assessment_card(
        ranker.corpus, targets[0], complete=True
    )
    assert "recording " + str(targets[0]) in questions[0].instructions
    answers = ranker.judgements(ids)
    assert answers[ids[0]] == {"fit": 0.9}
    assert all(
        q["type"] == "predicate" and "levels" not in q for r in api.requests for q in r["questions"]
    )


def test_predicate_does_not_reuse_rubric_cache_or_model(db):
    import hashlib
    from dataclasses import replace

    from crate_digger.judging.questions import ACTIVITY_FIT
    from crate_digger.ranking.requests import fit_requests
    from crate_digger.ranking.taste import VERSION

    own(db, "Owner - Song")
    add_set(db, "set", ["DJ"], ["New - Track"])
    activate(db)
    api = FakeApi()
    offline = judge(db, api, offline=True)
    ranker = Ranker(db, offline)
    ids, text, questions = next(iter(fit_requests(ranker, ranker.corpus.candidates())))
    old = replace(
        questions[0],
        type="score",
        levels=(
            ("Strong mismatch", "Clear contradictions; little support."),
            ("Leaning mismatch", "Contradictions outweigh support."),
            ("Uncertain", "Mixed or insufficient evidence."),
            ("Good fit", "Relevant support outweighs contradictions."),
            ("Strong fit", "Multiple strong connections; little contradiction."),
        ),
    )
    old_hash = offline.input_hash(old, text)
    assert old_hash != offline.input_hash(questions[0], text)
    settings = ranker.settings
    old_semantics = hashlib.sha256(
        json.dumps(
            [
                VERSION,
                settings.activity_session_half_life,
                settings.activity_addition_half_life,
                settings.activity_established_share,
                settings.activity_session_prior,
                "single-score-v1",
            ]
        ).encode()
    ).hexdigest()
    with db.connect() as conn:
        db.judgements.put(
            conn,
            old_hash,
            track_id=None,
            model=offline.backend.model,
            question=old.name,
            value=0.75,
        )
        stored = Model(weights={"fit": 8.0}, semantics=old_semantics).as_dict()
        db.settings.put(conn, "model", stored)
    fresh = Ranker(db, offline)
    assert fresh.model.weights["fit"] == 1.0
    assert fresh.judgements(ids)[ids[0]]["fit"] is None
    assert api.requests == []
    with db.connect() as conn:
        assert db.judgements.get(conn, old_hash) == 0.75
        assert db.settings.get(conn, "model") == stored
    online = judge(db, api)
    assert Ranker(db, online).judgements(ids)[ids[0]]["fit"] == 0.9
    assert Ranker(db, offline).judgements(ids)[ids[0]]["fit"] == 0.9
    assert len(api.requests) == 1
    assert ACTIVITY_FIT.type == "predicate" and not ACTIVITY_FIT.levels
