from pathlib import Path

from crate_digger.integrations.rekordbox.library import _content_to_track, parse_xml

FIXTURE = Path(__file__).parent / "fixtures" / "rekordbox_demo.xml"


def test_parse_xml_extracts_track_metadata() -> None:
    tracks = parse_xml(FIXTURE)
    assert len(tracks) == 4
    assert tracks[0].artist == "Sammy Virji"
    assert tracks[0].year == 2024
    assert tracks[0].play_count == 9
    assert tracks[0].location == "/Users/Ryan/Music/Collection/Sammy Virji/Late Tune.m4a"


def test_master_db_content_maps_to_track() -> None:
    class Content:
        ArtistName = "Ac Slater, Chris Lorenzo & Fly With Us"
        Title = "Seismic (Original Mix)"
        GenreName = "Bass House"
        ReleaseYear = "2023"
        BPM = "13200"
        StockDate = "2024-10-06 00:00:00"
        DJPlayCount = "1"
        Rating = "0"
        KeyName = "8A"
        FolderPath = "/Users/Ryan/Music/Collection/AC Slater - Seismic.mp3"

    track = _content_to_track(Content())

    assert track is not None
    assert track.artist == "Ac Slater, Chris Lorenzo & Fly With Us"
    assert track.date_added == "2024-10-06"
    assert track.year == 2023
    assert track.bpm == 132.0
    assert track.play_count == 1
