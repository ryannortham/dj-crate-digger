"""Install defaults and retirement of the track-question feature."""

import pytest
from conftest import FakeApi, add_set, judge, track_id

from crate_digger.db import Database
from crate_digger.db.migrations import MIGRATIONS
from crate_digger.db.settings import TasteSettings
from crate_digger.judging.questions import FIT
from crate_digger.ranking.cards import assessment_card, taste_card
from crate_digger.ranking.corpus import Corpus
from crate_digger.ranking.scorer import Model, Ranker, model_semantics

DEFAULT_NOTES = (
    "Find music new to me using my collection and listening history as the main evidence "
    "of fit. Familiar artists alone are weak support. Disfavour mainstream crossover hits "
    "and familiar-hit reworks without broadly penalising artists I collect. Prefer relevant "
    "discoveries over redundant versions; novelty alone is insufficient."
)


@pytest.mark.parametrize(
    "weight, half_life, expected_weight, expected_days",
    [
        (None, None, 1, 180),
        (0, 90, 1, 0),
        (1, 90, 1, 180),
        (2, 90, 1, 90),
        (5, 90, 1, 30),
        (10, 90, 1, 14),
        (0.37, 90, 0.37, 90),
        (0.37, None, 0.37, 90),
        (None, 137, 1, 137),
        (2, 137, 2, 137),
        (0.37, 137, 0.37, 137),
    ],
)
def test_track_age_migration_preserves_selected_preset_or_custom_values(
    tmp_path, weight, half_life, expected_weight, expected_days
):
    db = Database(tmp_path / "before-track-age.db")
    with db.connect() as conn:
        for number, script in enumerate(MIGRATIONS[:21], start=1):
            conn.executescript(f"{script}\nPRAGMA user_version = {number};")
        if weight is not None:
            db.settings.put(conn, "freshness_weight", weight)
        if half_life is not None:
            db.settings.put(conn, "freshness_half_life_days", half_life)
        db.settings.put(conn, "more_of", "Keep my preferences")
        db.settings.put(conn, "model", {"version": 7, "weights": {"fit": 1}})
        db.judgements.put(
            conn, "keep-answer", track_id=None, model="test", question="fit", value=0.8
        )
        answers = [tuple(r) for r in conn.execute("SELECT * FROM judgements")]
    db.migrate()
    with db.read() as conn:
        settings = db.settings.taste(conn)
        assert settings.freshness_weight == expected_weight
        assert settings.freshness_half_life_days == expected_days
        assert settings.more_of == "Keep my preferences"
        assert db.settings.get(conn, "model") == {"version": 7, "weights": {"fit": 1}}
        assert [tuple(r) for r in conn.execute("SELECT * FROM judgements")] == answers
        before = list(conn.iterdump())
    db.migrate()
    with db.read() as conn:
        assert list(conn.iterdump()) == before


@pytest.mark.parametrize("taste_model", ["legacy", "activity"])
def test_music_preferences_preserve_notes_and_retain_older_activity_assessments(db, taste_model):
    with db.connect() as conn:
        db.settings.set_taste(conn, "taste_model", taste_model)
    add_set(db, "https://fixture.test/preferences", ["Selector"], ["Maker - Discovery"])
    tid = track_id(db, "Maker - Discovery")
    api = FakeApi()
    initial = Ranker(db, judge(db, api))
    original_card = initial.taste(tid)
    initial.judgements([tid])
    assert len(api.requests) == 1
    with db.connect() as conn:
        db.settings.set_taste(conn, "more_of", "Popular singalong tracks")
        db.settings.set_taste(conn, "less_of", "Long minimal arrangements")
    changed = Ranker(db, judge(db, api, offline=True))
    assert "Popular singalong tracks" in changed.taste(tid)
    assert "Long minimal arrangements" in changed.taste(tid)
    assert DEFAULT_NOTES in changed.taste(tid)
    value = changed.judgements([tid])[tid].get("fit")
    if taste_model == "activity":
        assert value is not None
        assert tid in changed._using_retained
        assert tid not in changed.current_fit_ids
    else:
        assert value is None
    assert len(api.requests) == 1
    with db.connect() as conn:
        db.settings.set_taste(conn, "more_of", "")
        db.settings.set_taste(conn, "less_of", "")
    restored = Ranker(db, judge(db, api, offline=True))
    assert restored.taste(tid) == original_card
    assert restored.judgements([tid])[tid]["fit"] is not None
    assert len(api.requests) == 1


@pytest.mark.parametrize("taste_model", ["legacy", "activity"])
def test_new_install_uses_default_notes_in_assessments(db, taste_model):
    with db.connect() as conn:
        assert db.settings.taste(conn).notes == DEFAULT_NOTES == TasteSettings().notes
        db.settings.set_taste(conn, "taste_model", taste_model)
    add_set(db, "https://fixture.test/set", ["Selector"], ["Artist - Track"])
    tid = track_id(db, "Artist - Track")
    api = FakeApi()
    Ranker(db, judge(db, api)).judgements([tid])
    assert len(api.requests) == 1
    text = api.requests[0]["input"]
    if isinstance(text, list):
        text = "".join(part["text"] for message in text for part in message["content"])
    assert DEFAULT_NOTES in text
    db.migrate()
    with db.read() as conn:
        assert db.settings.taste(conn).notes == DEFAULT_NOTES


@pytest.mark.parametrize("notes", ["", "My saved notes"])
def test_reopening_never_restores_defaults_over_saved_notes(db, notes):
    with db.connect() as conn:
        db.settings.set_taste(conn, "notes", notes)
        before = list(conn.execute("SELECT * FROM settings"))
    db.migrate()
    with db.read() as conn:
        assert db.settings.taste(conn).notes == notes
        assert list(conn.execute("SELECT * FROM settings")) == before


@pytest.mark.parametrize("notes", [None, "", "Keep my existing taste"])
@pytest.mark.parametrize("had_traits", [False, True])
def test_upgrade_removes_traits_preserving_notes_and_fit_caches(tmp_path, notes, had_traits):
    db = Database(tmp_path / "previous.db")
    with db.connect() as conn:
        for number, script in enumerate(MIGRATIONS[:20], 1):
            conn.executescript(f"{script}\nPRAGMA user_version = {number};")
        if notes is not None:
            db.settings.set_taste(conn, "notes", notes)
        db.settings.put(conn, "trait_scale", 2)
        model = Model(
            semantics=model_semantics(db.settings.taste(conn)),
            weights={"fit": 0.7},
            bias=0.1,
            version=12,
            status="trained",
        ).as_dict() | {"trait_suggestions": {"vocals": -0.3}}
        db.settings.put(conn, "model", model)
        if had_traits:
            conn.execute(
                "INSERT INTO traits (name, question, weight, exclude_above, require_above, updated_at) VALUES ('vocals', 'Does it have vocals?', -0.5, NULL, NULL, 'then')"
            )
    add_set(db, "https://fixture.test/set", ["Selector"], ["Artist - Track"])
    tid = track_id(db, "Artist - Track")
    api = FakeApi()
    cached = judge(db, api, offline=True)
    with db.connect() as conn:
        db.reviews.set(conn, tid, "up")
        db.reviews.refresh_taste(conn)
        corpus = Corpus(conn, db.settings.taste(conn))
        card = taste_card(conn, corpus)
        text = f"{card}\n\n{assessment_card(corpus, tid)}"
        db.judgements.put(
            conn,
            cached.input_hash(FIT, text),
            track_id=tid,
            model=cached.backend.model,
            question="fit",
            value=0.75,
        )
        for question in ("trait_vocals", "intent", f"fit_{tid}"):
            db.judgements.put(
                conn,
                question,
                track_id=tid,
                model="test",
                question=question,
                value=0.8,
            )
        kept = {
            table: [tuple(row) for row in conn.execute(f"SELECT * FROM {table}")]
            for table in ("tracks", "reviews", "review_history", "taste_reviews", "tracklists")
        }
        kept_answers = [
            tuple(row)
            for row in conn.execute(
                "SELECT * FROM judgements WHERE question NOT GLOB 'trait_*' ORDER BY input_hash"
            )
        ]
        notes_row = conn.execute("SELECT * FROM settings WHERE key = 'notes'").fetchone()

    db.migrate()
    db.migrate()

    with db.read() as conn:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        assert (
            conn.execute("SELECT name FROM sqlite_master WHERE name = 'traits'").fetchone() is None
        )
        assert db.settings.get(conn, "trait_scale") is None
        assert "trait_scale" not in db.settings.taste(conn).model_dump()
        assert db.settings.taste(conn).notes == (notes or "")
        assert conn.execute("SELECT * FROM settings WHERE key = 'notes'").fetchone() == notes_row
        assert [
            tuple(row) for row in conn.execute("SELECT * FROM judgements ORDER BY input_hash")
        ] == kept_answers
        for table, rows in kept.items():
            assert [tuple(row) for row in conn.execute(f"SELECT * FROM {table}")] == rows
        assert taste_card(conn, Corpus(conn, db.settings.taste(conn))) == card
        loaded = Model.load(conn, db)
        assert loaded.version == 12
        assert loaded.weights["fit"] == (1 if had_traits else 0.7)
        assert loaded.status == ("neutral" if had_traits else "trained")
        assert "trait_suggestions" not in db.settings.get(conn, "model")
    assert cached.ask(tid, text, [FIT]) == {"fit": 0.75}
    assert api.requests == []
