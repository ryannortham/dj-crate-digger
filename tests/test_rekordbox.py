from crate_digger.integrations.rekordbox.library import _content_to_track, parse_master_db


def test_master_database_extracts_metadata(rekordbox_database) -> None:
    from crate_digger.integrations.rekordbox.source import select_rekordbox_source

    readable, _ = select_rekordbox_source(rekordbox_database.config)
    tracks = parse_master_db(readable)
    assert len(tracks) == 4
    assert tracks[0].artist == "Sammy Virji"
    assert tracks[0].year == 2024
    assert tracks[0].play_count == 9
    assert tracks[0].location == "/Music/Sammy Virji/Late Tune.m4a"
    assert rekordbox_database.opened == rekordbox_database.closed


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
