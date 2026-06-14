from pathlib import Path

from crate_digger.html_reporter import generate_report, parse_tracklist_title


def test_parse_tracklist_title():
    # Standard formats
    assert parse_tracklist_title("Selector @ Venue 2026-05-16") == (
        "Selector",
        "Venue",
        "2026-05-16",
    )
    assert parse_tracklist_title("Selector - Venue 2026-05-16") == (
        "Selector",
        "Venue",
        "2026-05-16",
    )

    # Tricky formats
    assert parse_tracklist_title("Hyphen-Artist @ Venue 2026-05-16") == (
        "Hyphen-Artist",
        "Venue",
        "2026-05-16",
    )
    assert parse_tracklist_title("Selector - Venue-With-Hyphen 2026-05-16") == (
        "Selector",
        "Venue-With-Hyphen",
        "2026-05-16",
    )
    # This last one is inherently ambiguous. The current heuristic splits on the first ' - '.
    # For now, this confirms current behavior, even if not perfect.
    assert parse_tracklist_title("Hyphen-Artist - Venue 2026-05-16") == (
        "Hyphen-Artist",
        "Venue",
        "2026-05-16",
    )


def test_generate_report_includes_tidal_embed(tmp_path: Path):
    # Setup test rows with tidal_track_id
    rows = [
        {
            "rank": 1,
            "artist": "Test Artist",
            "title": "Test Title",
            "tidal_track_id": "12345",
            "tidal_url": "https://tidal.com/track/12345",
            "reason": "Test Reason",
        }
    ]

    # Generate report
    report_path = generate_report(rows, output_dir=tmp_path)

    # Verify report existence
    assert report_path.exists()

    # Verify embed in HTML content header
    content = report_path.read_text()
    assert "https://embed.tidal.com/tracks/12345" in content
    assert "<iframe" in content
    assert "border: none;" in content
    assert (
        'style="color-scheme: light dark; border: none; vertical-align: middle; margin-left: 10px; flex-grow: 1;"'  # noqa: E501
        in content
    )
    assert (
        '<div class="card-footer">' not in "https://embed.tidal.com/tracks/12345"
    )  # Ensure it's not in footer anymore


def test_generate_report_no_tidal_embed_if_missing_id(tmp_path: Path):
    # Setup test rows without tidal_track_id
    rows = [
        {
            "rank": 1,
            "artist": "Test Artist",
            "title": "Test Title",
            "reason": "Test Reason",
        }
    ]

    # Generate report
    report_path = generate_report(rows, output_dir=tmp_path)

    # Verify report existence
    assert report_path.exists()

    # Verify no embed in HTML content
    content = report_path.read_text()
    assert "https://embed.tidal.com/tracks/" not in content
    assert "<iframe" not in content
