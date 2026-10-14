from pathlib import Path

from crate_digger.rekordbox import (
    _content_to_track,
    filter_rekordbox_tracks,
    parse_rekordbox_xml,
    split_rekordbox_artists,
)

FIXTURE = Path(__file__).parent / "fixtures" / "rekordbox_demo.xml"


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
        BPM = "13200"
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
    assert track.bpm == 132.0
    assert track.play_count == 1
    assert track.canonical_artist == "ac slater chris lorenzo fly with us"


def test_filter_rekordbox_tracks_ignores_configured_samples() -> None:
    tracks = parse_rekordbox_xml(FIXTURE)
    filtered = filter_rekordbox_tracks(tracks, ["Chase & Status"], ["House"])

    assert [track.artist for track in filtered] == ["Sammy Virji", "Anti Up, Chris Lake"]
