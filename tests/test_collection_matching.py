import pytest
from conftest import FakeApi, add_set, enable, judge, own, track_id

from crate_digger.collection.matching import collection_matches
from crate_digger.ranking.scorer import Ranker


@pytest.mark.parametrize(
    "discovery,copy",
    [
        (
            "John Summit & venbee - palm of my hands (Odd Mob Remix)",
            "John Summit, Venbee - Palm of My Hands (Odd Mob Extended Remix)",
        ),
        (
            "Odd Mob & OMNOM pres. HYPERBEAM - Mind Awake, Body Asleep",
            "Odd Mob, OMNOM (Hyperbeam) - Mind Awake, Body Asleep (Extended Mix)",
        ),
        (
            "Tame Impala - Let It Happen (OMNOM Remix)",
            "Tame Impala, OMNOM - Let It Happen (Omnom Remix)",
        ),
        (
            "Skrillex & Boys Noize ft. Opus III - Fine Day Anthem",
            "Skrillex, Boys Noize - Fine Day Anthem (Extended Mix)",
        ),
        (
            "Fred again.. & Skrillex & Four Tet ft. Lil Baby - Baby Again..",
            "Fred Again.., Skrillex, Four Tet - Baby Again.. (Original Mix)",
        ),
        ("it's murph - My Love (Rework)", "it's murph - My Love (Extended Rework)"),
        ("Artist - Song - Someone Remix", "Artist - Song (Someone Extended Remix)"),
    ],
)
def test_existing_discoveries_matching_collection_never_reach_judge(db, discovery, copy):
    add_set(db, "https://test/set", ["Selector"], [discovery, "Other - New song"])
    own(db, copy)
    enable(db)
    api = FakeApi()
    ranker = Ranker(db, judge(db, api))
    discovered_id, owned_id = track_id(db, discovery), track_id(db, copy)

    assert ranker.corpus.identity.owned[discovered_id] == owned_id
    queue = ranker.queue()
    assert [item["track_id"] for item in queue["items"]] == [track_id(db, "Other - New song")]
    assert len(api.requests) == 1
    assert ranker.score(discovered_id).excluded == f"already in collection: track {owned_id}"
    # The match is an eligibility check, not a destructive merge or invented owned copy.
    with db.connect() as conn:
        if discovered_id != owned_id:
            assert not db.tracks.get(conn, discovered_id)["owned"]
        conn.execute("UPDATE tracks SET owned = 0 WHERE id = ?", (owned_id,))
    assert discovered_id in Ranker(db).corpus.candidates()


@pytest.mark.parametrize(
    "discovery,copy",
    [
        ("Artist - Song (One Remix)", "Artist - Song (Two Remix)"),
        ("Artist - Song", "Artist - Song (Someone Remix)"),
        ("Artist - Song (Someone Remix)", "Artist - Song"),
        ("Artist - Long Song Name (VIP)", "Artist - Long Song Name"),
        ("Artist - Long Song Name VIP", "Artist - Long Song Name"),
        ("Artist - Song (Someone Remix)", "Artist - Song (Someone VIP Remix)"),
        ("Artist - Song Two", "Artist - Song"),
        ("Unrelated - Song", "Artist - Song"),
    ],
)
def test_different_recordings_remain_candidates(db, discovery, copy):
    own(db, copy)
    add_set(db, "https://test/set", ["Selector"], [discovery])
    assert track_id(db, discovery) in Ranker(db).corpus.candidates()


@pytest.mark.parametrize("version", ["Acappella", "Someone Club Mix", "Instrumental", "Live"])
def test_fuzzy_check_preserves_additional_version_labels(version):
    tracks = {
        1: {"artist": "Artist", "title": "Song", "owned": True},
        2: {"artist": "Artist feat. Singer", "title": f"Song ({version})", "owned": False},
    }
    assert collection_matches(tracks) == {}
