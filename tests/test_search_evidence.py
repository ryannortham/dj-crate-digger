"""Raw source-specific search evidence keeps policy outside the judge's input."""

import json

from conftest import add_set, own, review, track_id

from crate_digger.discovery.search_evidence import evidence
from crate_digger.ranking.corpus import Corpus


def cards(db, source="1001tracklists"):
    with db.connect() as conn:
        ids = [r[0] for r in conn.execute("SELECT id FROM people ORDER BY id")]
        return evidence(conn, db.settings.taste(conn), source, ids)


def test_raw_evidence_preserves_roles_dates_unknowns_and_source_boundaries(db):
    own(db, "Producer - Owned")
    add_set(db, "source:one", ["Selector"], ["Producer - Owned", "Other - Find"])
    add_set(db, "source:two", ["Elsewhere"], ["Other - Find"], source="other")
    review(db, "Other - Find", "up")
    taste, people = cards(db)
    parsed = json.loads(taste)
    assert parsed["owned_recordings"][0]["owned_copies"][0]["date_added"] == "2026-09-01"
    assert parsed["explicit_reviews"][0]["review"] == "up"
    entries = [json.loads(c) for c in people.values()]
    producer = next(c for c in entries if c["person"] == "Producer")
    selector = next(c for c in entries if c["person"] == "Selector")
    assert producer["credited_recordings"] and producer["source_tracklists"] == []
    assert selector["credited_recordings"] == []
    assert selector["source_tracklists"][0]["lineup"] == ["Selector"]
    assert selector["source_tracklists"][0]["recorded_at"] == "2026-10-01"
    assert not any(c["source_tracklists"] for c in entries if c["person"] == "Elsewhere")
    unknown = next(r for r in selector["recordings"] if r["artist"] == "Producer")
    assert unknown["review"] is None


def test_preference_changes_do_not_change_person_or_taste_input(db):
    own(db, "Producer - Owned")
    add_set(db, "source:one", ["Selector"], ["Producer - Owned", "Other - Find"])
    before = cards(db)
    with db.connect() as conn:
        db.people.set_pref(conn, "Producer", "producer", "block")
        db.people.set_pref(conn, "Selector", "dj", "favourite")
    assert cards(db) == before


def test_successful_find_evidence_survives_ownership_and_review_changes(db):
    from crate_digger.db.outcomes import successful

    add_set(db, "source:one", ["Selector"], ["Producer - Find"])
    review(db, "Producer - Find", "up")
    t = track_id(db, "Producer - Find")
    with db.connect() as conn:
        successful(
            conn,
            Corpus(conn, db.settings.taste(conn)),
            t,
            "review:test",
            {"type": "review", "review_id": 1, "verdict": "up"},
        )
    own(db, "Producer - Find")
    review(db, "Producer - Find", "down")
    _, people = cards(db)
    selector = next(json.loads(c) for c in people.values() if json.loads(c)["person"] == "Selector")
    assert selector["historical_successful_finds"][0]["basis"]["verdict"] == "up"
    assert selector["historical_successful_finds"][0]["current_review"] == "down"


def test_collection_relationships_distinguish_original_artist_and_remixer(db):
    own(db, "Original Artist - Song (Remixer Remix)")
    _, people = cards(db)
    entries = {json.loads(card)["person"]: json.loads(card) for card in people.values()}
    original = entries["Original Artist"]
    remixer = entries["Remixer"]
    assert original["collection_relationships"][0]["roles"] == ["artist"]
    assert remixer["collection_relationships"][0]["roles"] == ["remix"]
    assert original["collection_relationships"][0]["versions"] == ["remixer remix"]
    assert {c["name"]: c["role"] for c in original["recordings"][0]["credits"]} == {
        "Original Artist": "artist",
        "Remixer": "remix",
    }


def test_search_guidance_changes_only_search_input_not_track_taste_or_reviews(db):
    from crate_digger.ranking.cards import taste_card

    own(db, "Artist - Song")
    before_search = cards(db)
    with db.read() as conn:
        before_track = taste_card(conn, Corpus(conn, db.settings.taste(conn)))
        reviews = [tuple(r) for r in conn.execute("SELECT * FROM reviews")]
    with db.connect() as conn:
        db.settings.set_taste(conn, "search_target_notes", "Look for percussion-led sets")
    after_search = cards(db)
    assert json.loads(after_search[0])["owner_search_guidance"] == "Look for percussion-led sets"
    assert before_search[0] != after_search[0]
    with db.read() as conn:
        assert taste_card(conn, Corpus(conn, db.settings.taste(conn))) == before_track
        assert [tuple(r) for r in conn.execute("SELECT * FROM reviews")] == reviews
