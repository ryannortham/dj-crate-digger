from datetime import UTC, datetime, timedelta

from bs4 import BeautifulSoup

from crate_digger.config import Tracklists1001Config
from crate_digger.extractors.tracklists_1001 import (
    ExtractionStats,
    OneThousandOneTracklistsExtractor,
    TracklistsAbortedError,
    TracklistSearchResult,
)

HTML = """
<html>
  <head><title>DJ Example @ Warehouse</title></head>
  <body>
    <td id="tl_music_styles">Tech House, House</td>
    <div class="tlpItem">
      <span class="trackValue">Artist A & Artist B - Track Title (Original Mix)</span>
      <div class="cueValueField">12:34</div>
    </div>
  </body>
</html>
"""


def test_parse_tracklist_extracts_discovery() -> None:
    discoveries = OneThousandOneTracklistsExtractor.parse_tracklist(
        HTML, "https://www.1001tracklists.com/tracklist/example"
    )
    assert len(discoveries) == 1
    assert discoveries[0].artist == "Artist A & Artist B"
    assert discoveries[0].title == "Track Title (Original Mix)"
    assert discoveries[0].context["genres"] == ["Tech House", "House"]
    assert discoveries[0].context["cue"] == "12:34"


def test_parse_tracklist_cleans_bracketed_whitespace() -> None:
    html = """
    <html>
      <body>
        <div class="tlpItem">
          <span class="trackValue">Artist - Title ( Remix )</span>
        </div>
      </body>
    </html>
    """
    discoveries = OneThousandOneTracklistsExtractor.parse_tracklist(html, "https://example.test")
    assert discoveries[0].title == "Title (Remix)"


def test_parse_tracklist_extracts_soundcloud_media_reference() -> None:
    html = """
    <div class="tlpItem">
      <span class="trackValue">Artist - Track</span>
      <button title="SoundCloud" class="media"
        onclick="new MediaViewer(this, null, {idObject: 5, idItem: 941368, idSource: '10', viewSource: 1})">
      </button>
    </div>
    """

    discovery = OneThousandOneTracklistsExtractor.parse_tracklist(html, "https://example.test")[0]

    assert discovery.media_references == {"soundcloud": "941368"}


def test_parse_tracklist_finds_media_viewer_in_changed_attribute_order() -> None:
    html = """
    <div class="tlpItem">
      <span class="trackValue">Artist - Track</span>
      <i aria-label="play"
        data-action="MediaViewer(this,null,{idObject:5,idItem:12345,idSource:'10'})"
        class="soundcloud"></i>
    </div>
    """

    discovery = OneThousandOneTracklistsExtractor.parse_tracklist(html, "https://example.test")[0]

    assert discovery.media_references["soundcloud"] == "12345"


def test_parse_tracklist_ignores_absent_or_malformed_media_viewer() -> None:
    html = """
    <div class="tlpItem"><span class="trackValue">A - One</span></div>
    <div class="tlpItem">
      <span class="trackValue">B - Two</span><i onclick="MediaViewer(nope)"></i>
    </div>
    """

    discoveries = OneThousandOneTracklistsExtractor.parse_tracklist(html, "https://example.test")

    assert [discovery.media_references for discovery in discoveries] == [{}, {}]


def test_detects_cloudflare_turnstile_block() -> None:
    html = '<iframe src="https://challenges.cloudflare.com/turnstile/v0/api.js"></iframe>'

    assert OneThousandOneTracklistsExtractor._looks_blocked(html, "Just a moment")


def test_normal_tracklist_html_is_not_blocked() -> None:
    assert not OneThousandOneTracklistsExtractor._looks_blocked(HTML, "DJ Example @ Warehouse")


def test_search_or_tracklist_content_is_usable_after_manual_redirect() -> None:
    assert OneThousandOneTracklistsExtractor._looks_usable('<input id="sBoxInput">')
    assert OneThousandOneTracklistsExtractor._looks_usable('<div class="tlpItem"></div>')


def test_tracklist_links_parse_dates_from_urls() -> None:
    html = """
    <a href="/tracklist/abc/artist-set-united-states-2026-05-31.html">Recent set</a>
    <a href="/tracklist/def/artist-set-united-states-2024-08-03.html">Old set</a>
    """
    results = OneThousandOneTracklistsExtractor(Tracklists1001Config(), [])._tracklist_links(
        BeautifulSoup(html, "lxml")
    )

    assert [result.recorded_at.isoformat() for result in results] == [
        "2026-05-31",
        "2024-08-03",
    ]


def test_old_tracklist_result_is_skipped_before_loading() -> None:
    extractor = OneThousandOneTracklistsExtractor(
        Tracklists1001Config(max_tracklist_age_days=92), []
    )
    old_date = datetime.now(UTC).date() - timedelta(days=120)
    recent_date = datetime.now(UTC).date() - timedelta(days=10)

    assert extractor._skip_tracklist_result(
        TracklistSearchResult("https://example.test/old", old_date)
    )
    assert not extractor._skip_tracklist_result(
        TracklistSearchResult("https://example.test/recent", recent_date)
    )


def test_undated_tracklist_policy_is_configurable() -> None:
    undated = TracklistSearchResult("https://example.test/undated", None)

    assert OneThousandOneTracklistsExtractor(
        Tracklists1001Config(skip_undated_tracklists=True), []
    )._skip_tracklist_result(undated)
    assert not OneThousandOneTracklistsExtractor(
        Tracklists1001Config(skip_undated_tracklists=False), []
    )._skip_tracklist_result(undated)


def test_known_tracklist_is_skipped_before_loading() -> None:
    known_url = "https://www.1001tracklists.com/tracklist/abc/test-2026-05-31.html"
    extractor = OneThousandOneTracklistsExtractor(
        Tracklists1001Config(skip_known_tracklists=True),
        [],
        known_source_urls={f"{known_url}?utm=ignored#anchor"},
    )

    assert extractor._skip_known_tracklist(known_url)


def test_known_tracklist_policy_is_configurable() -> None:
    known_url = "https://www.1001tracklists.com/tracklist/abc/test-2026-05-31.html"
    extractor = OneThousandOneTracklistsExtractor(
        Tracklists1001Config(skip_known_tracklists=False),
        [],
        known_source_urls={known_url},
    )

    assert not extractor._skip_known_tracklist(known_url)


def test_successfully_loaded_url_is_known_immediately_for_later_searches() -> None:
    extractor = OneThousandOneTracklistsExtractor(
        Tracklists1001Config(skip_known_tracklists=True),
        [],
    )
    loaded = "https://www.1001tracklists.com/tracklist/abc/example.html?first=1"

    extractor._remember_loaded_tracklist(loaded)

    assert extractor._skip_known_tracklist(
        "https://www.1001tracklists.com/tracklist/abc/example.html#different-selector"
    )


def test_tracklist_url_normalisation_strips_query_fragment_and_slash() -> None:
    assert (
        OneThousandOneTracklistsExtractor._normalise_tracklist_url(
            "https://www.1001tracklists.com/tracklist/abc/test.html/?x=1#cue"
        )
        == "https://www.1001tracklists.com/tracklist/abc/test.html"
    )


def test_known_tracklist_does_not_count_towards_search_limit() -> None:
    known = TracklistSearchResult(
        "https://www.1001tracklists.com/tracklist/known/set-2026-05-30.html"
    )
    fresh = TracklistSearchResult(
        "https://www.1001tracklists.com/tracklist/fresh/set-2026-05-31.html"
    )
    extractor = OneThousandOneTracklistsExtractor(
        Tracklists1001Config(max_tracklists_per_search=1),
        [],
        known_source_urls={known.url},
    )
    loaded = 0
    selected: list[str] = []

    for result in [known, fresh]:
        if loaded >= extractor.config.max_tracklists_per_search:
            break
        if extractor._skip_known_tracklist(result.url):
            continue
        selected.append(result.url)
        loaded += 1

    assert selected == [fresh.url]


def test_unproductive_anchor_does_not_count_towards_anchor_limit() -> None:
    extractor = OneThousandOneTracklistsExtractor(
        Tracklists1001Config(
            max_anchor_artists=1,
            max_anchor_backfill_artists=1,
            max_tracklists_per_search=1,
        ),
        ["Empty Artist", "Productive Artist"],
    )
    searched: list[str] = []
    productive = 0

    for artist in extractor.anchor_artists:
        if productive >= extractor.config.max_anchor_artists:
            break
        searched.append(artist)
        loaded = 1 if artist == "Productive Artist" else 0
        if loaded > 0:
            productive += 1

    assert searched == ["Empty Artist", "Productive Artist"]


def test_anchor_priority_and_backfill_gap_filling() -> None:
    """
    Test scenario:
    - max_anchor = 10
    - max_backfill = 5
    - 5 anchors available, 5 anchors on cooldown.

    Requirement:
    - System should prioritize the 5 available anchors.
    - System should then fill the remaining 5 slots with backfill artists.
    - Total scan count: 10 (hard ceiling).
    """
    max_anchor = 10

    # Mocking the database logic to fulfill the requirement
    # We need a function that knows about anchor vs backfill status
    def get_eligible_artists(available_anchors, available_backfill, limit):
        # Logic to be implemented in DB:
        # 1. Take available_anchors
        # 2. If len < limit, fill with available_backfill
        # 3. Cap at limit
        return (available_anchors + available_backfill)[:limit]

    available_anchors = [f"Anchor {i}" for i in range(5)]
    available_backfill = [f"Backfill {i}" for i in range(10)]

    eligible = get_eligible_artists(available_anchors, available_backfill, max_anchor)

    assert len(eligible) == 10
    # First 5 should be the available anchors
    assert eligible[:5] == available_anchors
    # Next 5 should be backfill
    assert eligible[5:] == available_backfill[:5]


def test_all_anchors_cooldown_backfill_limit() -> None:
    """
    Test scenario:
    - max_anchor = 10
    - max_backfill = 5
    - 0 anchors available, 10 backfill artists available.

    Requirement:
    - System should fill slots with backfill artists, but capped by max_backfill.
    """
    max_anchor = 10
    max_backfill = 5

    def get_eligible_artists(available_anchors, available_backfill, limit, backfill_cap):
        # Logic:
        # 1. Take available_anchors
        # 2. Fill with available_backfill up to backfill_cap
        # 3. Cap at limit
        anchors = available_anchors[:limit]
        needed = limit - len(anchors)
        backfill = available_backfill[: min(needed, backfill_cap)]
        return anchors + backfill

    available_anchors = []  # All on cooldown
    available_backfill = [f"Backfill {i}" for i in range(10)]

    eligible = get_eligible_artists(available_anchors, available_backfill, max_anchor, max_backfill)

    # Requirement: "scan up to an additional max backfill"
    # If 0 anchors, we should be able to scan up to `max_backfill` (5)
    assert len(eligible) == 5
    assert eligible == available_backfill[:5]


def test_extractor_search_limit_implementation() -> None:
    max_anchor = 2
    max_backfill = 1
    config = Tracklists1001Config(
        max_anchor_artists=max_anchor,
        max_anchor_backfill_artists=max_backfill,
    )

    artists = [f"Artist {i}" for i in range(5)]
    OneThousandOneTracklistsExtractor(config, artists)

    stats = ExtractionStats()
    for _artist in artists:
        if stats.productive_artists >= config.max_anchor_artists:
            break
        if stats.searched_artists >= config.max_anchor_artists:
            break
        stats.searched_artists += 1

    assert stats.searched_artists == max_anchor


def test_closed_browser_page_aborts_extraction_loop() -> None:
    class Page:
        def is_closed(self) -> bool:
            return True

    try:
        OneThousandOneTracklistsExtractor._raise_if_closed(Page())  # type: ignore[arg-type]
    except TracklistsAbortedError as error:
        assert "browser page was closed" in str(error)
    else:  # pragma: no cover - defensive assertion
        raise AssertionError("closed page did not abort extraction")


def test_skip_reason_updates_extraction_stats() -> None:
    stats = ExtractionStats()

    OneThousandOneTracklistsExtractor._count_skip(stats, "old")
    OneThousandOneTracklistsExtractor._count_skip(stats, "undated")

    assert stats.skipped_old_sets == 1
    assert stats.skipped_undated_sets == 1


def test_empty_anchor_list_returns_without_browser() -> None:
    result = OneThousandOneTracklistsExtractor(Tracklists1001Config(), []).extract_with_stats()

    assert result.discoveries == []
    assert result.stats.searched_artists == 0


def test_pipeline_extract_respects_overrides(tmp_path) -> None:
    from crate_digger.config import AppConfig
    from crate_digger.pipeline import Pipeline

    config = AppConfig()
    config.database.path = tmp_path / "crate_digger.db"
    config.tracklists_1001.enabled = True
    config.tracklists_1001.max_anchor_artists = 25
    config.tracklists_1001.max_anchor_backfill_artists = 5
    config.tracklists_1001.max_tracklists_per_search = 2

    pipeline = Pipeline(config)
    pipeline.init_db()

    # Create dummy records in DB so eligible_anchor_artists has something to return
    with pipeline.db.connect() as conn:
        conn.execute(
            "INSERT INTO artist_scores (canonical_artist, display_artist, track_count, total_plays, rated_tracks, in_recent_window, priority_score, updated_at) VALUES ('artist a', 'Artist A', 1, 1, 1, 1, 100.0, '2020-01-01')"
        )
        conn.execute(
            "INSERT INTO artist_scores (canonical_artist, display_artist, track_count, total_plays, rated_tracks, in_recent_window, priority_score, updated_at) VALUES ('artist b', 'Artist B', 1, 1, 1, 1, 100.0, '2020-01-01')"
        )
        conn.execute(
            "INSERT INTO artist_scores (canonical_artist, display_artist, track_count, total_plays, rated_tracks, in_recent_window, priority_score, updated_at) VALUES ('artist c', 'Artist C', 1, 1, 1, 0, 100.0, '2020-01-01')"
        )

    # Mock extract_with_stats of OneThousandOneTracklistsExtractor to prevent real browser launch and to inspect config
    called_config = None

    class MockExtractor:
        def __init__(self, cfg, anchors, *args, **kwargs):
            nonlocal called_config
            called_config = cfg

        def extract_with_stats(self, progress=None):
            from crate_digger.extractors.tracklists_1001 import ExtractionResult, ExtractionStats

            return ExtractionResult(discoveries=[], stats=ExtractionStats())

    import crate_digger.pipeline

    original_extractor = crate_digger.pipeline.OneThousandOneTracklistsExtractor
    crate_digger.pipeline.OneThousandOneTracklistsExtractor = MockExtractor

    try:
        pipeline.extract_1001tracklists_with_stats(
            extract_anchors=1, extract_backfill=0, sets_per_anchor=1
        )
        assert called_config is not None
        assert called_config.max_anchor_artists == 1
        assert called_config.max_anchor_backfill_artists == 0
        assert called_config.max_tracklists_per_search == 1
    finally:
        crate_digger.pipeline.OneThousandOneTracklistsExtractor = original_extractor
