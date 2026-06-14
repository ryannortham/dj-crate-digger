from pathlib import Path

from crate_digger.db import Database
from crate_digger.models import RekordboxTrack
from crate_digger.normalise import canonical_key
from crate_digger.rekordbox import (
    _content_to_track,
    filter_rekordbox_tracks,
    parse_rekordbox_xml,
    split_rekordbox_artists,
)

FIXTURE = Path(__file__).parent / "fixtures" / "rekordbox_demo.xml"


def _track(
    artist: str,
    title: str,
    date_added: str,
    play_count: int = 0,
    rating: int = 0,
) -> RekordboxTrack:
    canonical_artist, canonical_title, key = canonical_key(
        artist, title, split_artist_joiners=False
    )
    return RekordboxTrack(
        artist=artist,
        title=title,
        canonical_artist=canonical_artist,
        canonical_title=canonical_title,
        canonical_key=key,
        date_added=date_added,
        play_count=play_count,
        rating=rating,
    )


def test_rekordbox_artist_split_handles_various_joiners() -> None:
    assert split_rekordbox_artists("Anti Up, Chris Lake") == ["Anti Up", "Chris Lake"]
    assert split_rekordbox_artists("Chase & Status") == ["Chase", "Status"]
    assert split_rekordbox_artists("Dom Dolla & Tiga") == ["Dom Dolla", "Tiga"]


def test_parse_rekordbox_xml_extracts_track_metadata() -> None:
    tracks = parse_rekordbox_xml(FIXTURE)
    assert len(tracks) == 4
    assert tracks[0].artist == "Sammy Virji"
    assert tracks[0].year == 2024
    assert tracks[0].play_count == 9
    assert tracks[0].location == "/Users/Ryan/Music/Collection/Sammy Virji/Late Tune.m4a"
    assert tracks[2].canonical_artist == "chase status"


def test_rekordbox_master_db_content_maps_to_track() -> None:
    class Content:
        ID = "123"
        ArtistName = "Ac Slater, Chris Lorenzo & Fly With Us"
        Title = "Seismic (Original Mix)"
        GenreName = "Bass House"
        ReleaseYear = "2023"
        BPM = "132"
        StockDate = "2024-10-06 00:00:00"
        DJPlayCount = "1"
        Rating = "0"
        KeyName = "8A"
        Commnt = ""
        FolderPath = "/Users/Ryan/Music/Collection/AC Slater - Seismic.mp3"

    track = _content_to_track(Content())

    assert track is not None
    assert track.track_id == "123"
    assert track.artist == "Ac Slater, Chris Lorenzo & Fly With Us"
    assert track.date_added == "2024-10-06"
    assert track.year == 2023
    assert track.play_count == 1
    assert track.canonical_artist == "ac slater chris lorenzo fly with us"


def test_filter_rekordbox_tracks_ignores_configured_samples() -> None:
    tracks = parse_rekordbox_xml(FIXTURE)
    filtered = filter_rekordbox_tracks(tracks, ["Chase & Status"], ["House"])

    assert [track.artist for track in filtered] == ["Sammy Virji", "Anti Up, Chris Lake"]


def test_artist_priority_filters_by_recent_window_then_scores_by_weights(tmp_path: Path) -> None:
    db = Database(tmp_path / "crate_digger.db")
    db.init()
    db.library.upsert_rekordbox_tracks(parse_rekordbox_xml(FIXTURE), recent_track_window=2)

    rows = db.library.artist_priority_rows(limit=10)

    assert [row["display_artist"] for row in rows] == ["Sammy Virji", "Anti Up", "Chris Lake"]
    assert "Chase & Status" not in [row["display_artist"] for row in rows]


def test_track_count_beats_play_count_inside_recent_window(tmp_path: Path) -> None:
    tracks = [
        _track("Depth Artist", "Track One", "2024-11-30", play_count=1),
        _track("Depth Artist", "Track Two", "2024-11-30", play_count=1),
        _track("Depth Artist", "Track Three", "2024-11-30", play_count=1),
        _track("Played Artist", "Big Play", "2024-11-30", play_count=10),
    ]
    db = Database(tmp_path / "crate_digger.db")
    db.init()
    db.library.upsert_rekordbox_tracks(tracks, recent_track_window=4)

    rows = db.library.artist_priority_rows(limit=10)

    assert rows[0]["display_artist"] == "Depth Artist"
    assert rows[1]["display_artist"] == "Played Artist"
    assert rows[0]["track_count"] == 3
    assert rows[1]["total_plays"] == 10


def test_play_count_beats_recency_for_one_track_artists(tmp_path: Path) -> None:
    tracks = [
        _track("New Low Play", "Newest", "2024-11-30", play_count=1),
        _track("Older High Play", "Older", "2024-11-17", play_count=6),
    ]
    db = Database(tmp_path / "crate_digger.db")
    db.init()
    db.library.upsert_rekordbox_tracks(tracks, recent_track_window=2)

    rows = db.library.artist_priority_rows(limit=10)

    assert [row["display_artist"] for row in rows] == ["Older High Play", "New Low Play"]


def test_artist_priority_uses_recent_stats_with_lifetime_as_small_prior(tmp_path: Path) -> None:
    tracks = [
        _track("Entrenched Artist", f"Old {index}", f"2024-01-{index:02d}", play_count=5)
        for index in range(1, 11)
    ] + [
        _track("Current Artist", "Current One", "2024-11-30", play_count=1),
        _track("Current Artist", "Current Two", "2024-11-29", play_count=1),
    ]
    db = Database(tmp_path / "crate_digger.db")
    db.init()
    db.library.upsert_rekordbox_tracks(tracks, recent_track_window=2)

    rows = db.library.artist_priority_rows(limit=10)

    assert [row["display_artist"] for row in rows] == ["Current Artist"]
    assert rows[0]["track_count"] == 2
    assert rows[0]["total_plays"] == 2


def test_old_tracks_do_not_inflate_recent_artist_stats(tmp_path: Path) -> None:
    tracks = [
        _track("Current Artist", "Old One", "2024-01-01", play_count=10),
        _track("Current Artist", "Current One", "2024-11-30", play_count=1),
        _track("Other Artist", "Current Two", "2024-11-29", play_count=1),
    ]
    db = Database(tmp_path / "crate_digger.db")
    db.init()
    db.library.upsert_rekordbox_tracks(tracks, recent_track_window=2)

    rows = db.library.artist_priority_rows(limit=10)
    current = next(row for row in rows if row["display_artist"] == "Current Artist")

    assert current["track_count"] == 1
    assert current["total_plays"] == 1
