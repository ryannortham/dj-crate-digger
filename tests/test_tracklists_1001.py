from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import pytest
from bs4 import BeautifulSoup

from crate_digger.integrations.tracklists_1001 import extractor as tracklists_1001
from crate_digger.integrations.tracklists_1001.extractor import (
    OneThousandOneTracklistsExtractor,
    TracklistsAbortedError,
    TracklistsBlockedError,
    TracklistSearchResult,
    TracklistsTimeoutError,
)
from crate_digger.integrations.tracklists_1001.plugin import Tracklists1001, Tracklists1001Config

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


def extractor(**config) -> OneThousandOneTracklistsExtractor:
    return OneThousandOneTracklistsExtractor(Tracklists1001Config(**config), [])


def test_parse_tracklist_extracts_discovery() -> None:
    discoveries = OneThousandOneTracklistsExtractor.parse_tracklist(
        HTML, "https://www.1001tracklists.com/tracklist/example"
    )
    assert len(discoveries) == 1
    assert discoveries[0].artist == "Artist A & Artist B"
    assert discoveries[0].title == "Track Title (Original Mix)"
    assert discoveries[0].context["genres"] == ["Tech House", "House"]
    assert discoveries[0].context["cue"] == "12:34"


def test_parse_tracklist_reads_global_play_counts() -> None:
    html = """
    <div class="tlpItem">
      <span class="trackValue">FISHER - Losing It</span>
      <span class="badge playC" title="total tracklist plays"><i></i><span>2,974</span></span>
    </div>
    <div class="tlpItem">
      <span class="trackValue">Chris Lake - ID</span>
    </div>
    <div class="tlpItem">
      <span class="trackValue">Pending - Badge</span>
      <span class="badge playC" title="total tracklist plays"></span>
    </div>
    """
    discoveries = OneThousandOneTracklistsExtractor.parse_tracklist(html, "https://example.test")
    assert [d.context["plays"] for d in discoveries] == [2974, None, None]


def test_parse_tracklist_cleans_bracketed_whitespace() -> None:
    html = """
    <div class="tlpItem">
      <span class="trackValue">Artist - Title ( Remix )</span>
    </div>
    """
    discoveries = OneThousandOneTracklistsExtractor.parse_tracklist(html, "https://example.test")
    assert discoveries[0].title == "Title (Remix)"


def test_detects_cloudflare_turnstile_block() -> None:
    html = '<iframe src="https://challenges.cloudflare.com/turnstile/v0/api.js"></iframe>'

    assert OneThousandOneTracklistsExtractor._looks_blocked(html, "Just a moment")


def test_normal_tracklist_html_is_not_blocked() -> None:
    assert not OneThousandOneTracklistsExtractor._looks_blocked(HTML, "DJ Example @ Warehouse")


def test_turnstile_artist_is_not_a_challenge() -> None:
    html = HTML.replace(
        "Artist A & Artist B - Track Title (Original Mix)",
        "Turnstile - Look Out For Me (KETTAMA Remix)",
    )
    assert not OneThousandOneTracklistsExtractor._looks_blocked(
        html, "Turnstile @ Warehouse", "https://www.1001tracklists.com/tracklist/turnstile.html"
    )


def test_turnstile_widget_still_blocks_a_page_with_tracks() -> None:
    html = HTML + '<div class="cf-turnstile" data-sitekey="example"></div>'
    assert OneThousandOneTracklistsExtractor._looks_blocked(html, "DJ Example @ Warehouse")


def test_search_or_tracklist_content_is_usable_after_manual_redirect() -> None:
    assert OneThousandOneTracklistsExtractor._looks_usable('<input id="sBoxInput">')
    assert OneThousandOneTracklistsExtractor._looks_usable('<div class="tlpItem"></div>')


def test_tracklist_links_parse_dates_from_urls() -> None:
    html = """
    <a href="/tracklist/abc/artist-set-united-states-2026-05-31.html">Recent set</a>
    <a href="/tracklist/def/artist-set-united-states-2024-08-03.html">Old set</a>
    """
    results = extractor()._tracklist_links(BeautifulSoup(html, "lxml"))

    assert [result.recorded_at.isoformat() for result in results] == [
        "2026-05-31",
        "2024-08-03",
    ]


def test_search_matches_credited_djs_not_event_names_or_partial_names():
    html = """
    <a href="/tracklist/event/set.html">Bruno Furlan @ Northern Lights Music Festival</a>
    <a href="/tracklist/other/set.html">Lights Out @ Warehouse</a>
    <a href="/tracklist/solo/set.html">LIGHTS @ Warehouse</a>
    <a href="/tracklist/b2b/set.html">Other DJ b2b Lights @ Warehouse</a>
    <a href="/tracklist/radio/set.html">Lights - Radio Show 001</a>
    <a href="/tracklist/duo/set.html">Lights &amp; Other DJ @ Warehouse</a>
    """
    results = extractor()._tracklist_links(BeautifulSoup(html, "lxml"), "Lights")
    assert [result.url.split("/")[-2] for result in results] == ["solo", "b2b", "radio", "duo"]
    duo = extractor()._tracklist_links(BeautifulSoup(html, "lxml"), "Lights & Other DJ")
    assert [result.url.split("/")[-2] for result in duo] == ["duo"]


def test_search_submits_the_name_and_filters_the_actual_results(browser_page):
    page = browser_page
    submitted = []

    def route(request):
        if "/search?" in request.request.url:
            submitted.append(request.request.url)
            return request.fulfill(
                body="""
                <div id="csMiddle">
                <a href="/tracklist/wrong/set.html">Bruno Furlan @ Northern Lights Festival</a>
                <a href="/tracklist/right/set.html">Lights @ Warehouse</a>
                </div>
            """,
                content_type="text/html",
            )
        request.fulfill(
            body="""
            <form action="/search">
                <select id="sBoxSel" name="search_selection"><option value="9">Sets</option></select>
                <input id="sBoxInput" name="main_search" value="previous search">
            </form>
        """,
            content_type="text/html",
        )

    page.route("**/*", route)
    results = extractor()._search_artist(page, "Lights")
    assert len(submitted) == 1
    assert "main_search=Lights" in submitted[0]
    assert [r.url for r in results] == ["https://www.1001tracklists.com/tracklist/right/set.html"]


def test_browser_read_retries_a_timeout_once_and_reports_it(monkeypatch):
    attempts, events, delays = [], [], []

    def read():
        attempts.append(1)
        if len(attempts) == 1:
            raise TracklistsTimeoutError("temporary timeout")
        return "loaded"

    monkeypatch.setattr(OneThousandOneTracklistsExtractor, "_jittered_sleep", delays.append)
    result = extractor()._read_with_retry(read, lambda e, p: events.append((e, p)), "Layton")
    assert result == "loaded"
    assert len(attempts) == 2 and delays == [2.0]
    assert events == [("source_retry", {"target": "Layton", "reason": "temporary timeout"})]


@pytest.mark.parametrize(
    "error,expected_attempts",
    [
        (TracklistsTimeoutError("timeout"), 2),
        (TracklistsBlockedError("verification"), 1),
        (TracklistsAbortedError("browser page was closed"), 1),
    ],
)
def test_browser_retry_is_bounded_and_never_retries_challenges(
    monkeypatch, error, expected_attempts
):
    attempts = []

    def read():
        attempts.append(1)
        raise error

    monkeypatch.setattr(OneThousandOneTracklistsExtractor, "_jittered_sleep", lambda _: None)
    with pytest.raises(type(error)):
        extractor()._read_with_retry(read, None, "selector")
    assert len(attempts) == expected_attempts


@pytest.mark.parametrize("challenge", [False, True])
def test_navigation_timeout_checks_for_a_challenge_before_retrying(challenge):
    class Page:
        url = "https://www.1001tracklists.com/"

        def goto(self, *args, **kwargs):
            raise tracklists_1001.TimeoutError("navigation timed out")

        def is_closed(self):
            return False

        def content(self):
            return '<div class="cf-turnstile"></div>' if challenge else '<input id="sBoxInput">'

        def title(self):
            return "1001tracklists"

    error = TracklistsBlockedError if challenge else TracklistsTimeoutError
    with pytest.raises(error):
        extractor(save_debug_artifacts=False)._search_artist(Page(), "Layton Giordani")


def test_search_without_a_results_container_is_not_cached_as_empty(browser_page):
    page = browser_page
    page.route(
        "**/*",
        lambda r: r.fulfill(
            body="""
        <form action="/search">
            <select id="sBoxSel"><option value="9">Sets</option></select>
            <input id="sBoxInput" name="main_search">
        </form>
    """,
            content_type="text/html",
        ),
    )
    with pytest.raises(TracklistsTimeoutError, match="results did not load"):
        extractor(save_debug_artifacts=False)._search_artist(page, "Layton Giordani")


def test_set_rows_timing_out_are_not_an_empty_success():
    class Page:
        url = "https://www.1001tracklists.com/tracklist/test/set.html"

        def goto(self, *args, **kwargs): ...

        def wait_for_selector(self, *args, **kwargs):
            raise tracklists_1001.TimeoutError("rows did not load")

        def is_closed(self):
            return False

        def content(self):
            return '<input id="sBoxInput">'

        def title(self):
            return "Layton Giordani @ Warehouse"

    with pytest.raises(TracklistsTimeoutError, match="set page timed out"):
        extractor(save_debug_artifacts=False)._load_tracklist(Page(), Page.url)


def test_incomplete_page_is_retryable_without_claiming_a_verification_challenge():
    class Page:
        url = "https://www.1001tracklists.com/"

        def content(self):
            return "<html><title>Temporarily unavailable</title><body></body></html>"

        def title(self):
            return "Temporarily unavailable"

    with pytest.raises(TracklistsTimeoutError, match="incomplete page"):
        extractor(save_debug_artifacts=False)._detect_block(Page(), "search")


def test_old_tracklist_result_is_skipped_before_loading() -> None:
    today = datetime.now(UTC).date()
    old = TracklistSearchResult("https://example.test/old", today - timedelta(days=120))
    recent = TracklistSearchResult("https://example.test/recent", today - timedelta(days=10))

    assert extractor(max_tracklist_age_days=92)._tracklist_result_skip_reason(old) == "old"
    assert extractor(max_tracklist_age_days=92)._tracklist_result_skip_reason(recent) is None


def test_undated_tracklist_policy_is_configurable() -> None:
    undated = TracklistSearchResult("https://example.test/undated", None)

    skip = extractor(skip_undated_tracklists=True)._tracklist_result_skip_reason(undated)
    keep = extractor(skip_undated_tracklists=False)._tracklist_result_skip_reason(undated)

    assert skip == "undated" and keep is None


def test_known_tracklist_is_skipped_before_loading() -> None:
    known_url = "https://www.1001tracklists.com/tracklist/abc/test-2026-05-31.html"
    known = OneThousandOneTracklistsExtractor(
        Tracklists1001Config(skip_known_tracklists=True),
        [],
        known_source_urls={f"{known_url}?utm=ignored#anchor"},
    )
    unchecked = OneThousandOneTracklistsExtractor(
        Tracklists1001Config(skip_known_tracklists=False), [], known_source_urls={known_url}
    )

    assert known._skip_known_tracklist(known_url)
    assert not unchecked._skip_known_tracklist(known_url)


def test_successfully_loaded_url_is_known_immediately_for_later_searches() -> None:
    loader = extractor(skip_known_tracklists=True)

    loader._remember_loaded_tracklist(
        "https://www.1001tracklists.com/tracklist/abc/example.html?utm_source=search"
    )

    assert loader._skip_known_tracklist(
        "https://www.1001tracklists.com/tracklist/abc/example.html#different-selector"
    )


def test_tracklist_url_normalisation_strips_tracking_fragment_and_slash() -> None:
    assert (
        OneThousandOneTracklistsExtractor._normalise_tracklist_url(
            "https://www.1001tracklists.com/tracklist/abc/test.html/?utm_source=search#cue"
        )
        == "https://www.1001tracklists.com/tracklist/abc/test.html"
    )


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


def test_empty_artist_list_returns_without_browser() -> None:
    result = extractor().search()

    assert result.discoveries == [] and result.stats.artist_checks == []


def test_challenge_page_ends_search_as_blocked_without_waiting(monkeypatch) -> None:
    class Page:
        url = "https://www.1001tracklists.com/"

        def goto(self, *args, **kwargs) -> None: ...
        def is_closed(self) -> bool:
            return False

        def content(self) -> str:
            return '<iframe src="https://challenges.cloudflare.com/turnstile"></iframe>'

        def title(self) -> str:
            return "Just a moment..."

        def set_default_timeout(self, timeout) -> None: ...

    class Browser:
        def new_page(self) -> Page:
            return Page()

        def close(self) -> None: ...

    @contextmanager
    def fake_playwright():
        yield None

    def no_input(*args):
        raise AssertionError("must not wait for input")

    monkeypatch.setattr(tracklists_1001, "sync_playwright", fake_playwright)
    monkeypatch.setattr(tracklists_1001.Stealth, "apply_stealth_sync", lambda self, page: None)
    monkeypatch.setattr(
        OneThousandOneTracklistsExtractor, "_launch_browser", lambda self, pw: Browser()
    )
    monkeypatch.setattr("builtins.input", no_input)
    config = Tracklists1001Config(save_debug_artifacts=False, delay_between_artists_seconds=0)

    result = OneThousandOneTracklistsExtractor(config, ["Search target"]).search()

    assert result.stats.blocked
    assert [check["outcome"] for check in result.stats.artist_checks] == ["blocked"]


def test_the_source_reads_curators_event_date_and_plays_from_the_page() -> None:
    html = """
    <html><head><title>Odd Mob &amp; OMNOM @ Desert Sky, Coachella 2026-04-09</title></head>
    <body><div class="tlpItem">
      <span class="trackValue">FISHER - Losing It</span>
      <span class="badge playC" title="total tracklist plays"><span>2,974</span></span>
    </div></body></html>
    """
    url = "https://www.1001tracklists.com/tracklist/x/odd-mob.html"
    source = Tracklists1001(Tracklists1001Config(), duos=["Odd Mob & OMNOM"])

    [tracklist] = source._tracklists(OneThousandOneTracklistsExtractor.parse_tracklist(html, url))

    assert (tracklist.source, tracklist.kind, tracklist.recorded_at) == (
        "1001tracklists",
        "set",
        "2026-04-09",
    )
    assert tracklist.curators == ["Odd Mob & OMNOM"] and tracklist.event == "Desert Sky, Coachella"
    assert tracklist.entries[0].signals == {"plays": 2974}
    assert source.handles(url) and not source.handles("https://crates.test/chart/1")


def test_preparation_reuses_downloaded_set_contents_during_search_refresh(monkeypatch):
    from types import SimpleNamespace

    import pytest

    source = Tracklists1001(
        Tracklists1001Config(
            delay_between_artists_seconds=0,
            delay_between_tracklists_seconds=0,
        )
    )
    url = "https://www.1001tracklists.com/tracklist/test/set.html"
    [cached] = source._tracklists(OneThousandOneTracklistsExtractor.parse_tracklist(HTML, url))
    page = SimpleNamespace(is_closed=lambda: False, set_default_timeout=lambda value: None)
    browser = SimpleNamespace(new_page=lambda: page, close=lambda: None)

    @contextmanager
    def playwright():
        yield None

    monkeypatch.setattr(tracklists_1001, "sync_playwright", playwright)
    monkeypatch.setattr(tracklists_1001.Stealth, "apply_stealth_sync", lambda self, page: None)
    monkeypatch.setattr(OneThousandOneTracklistsExtractor, "_launch_browser", lambda *args: browser)
    monkeypatch.setattr(
        OneThousandOneTracklistsExtractor,
        "_search_artist",
        lambda *args: [TracklistSearchResult(url, datetime.now(UTC).date())],
    )
    monkeypatch.setattr(
        OneThousandOneTracklistsExtractor,
        "_load_tracklist",
        lambda *args: pytest.fail("Prepared set must not be downloaded again"),
    )
    result = source.prepare("Selector", set(), {url: cached})
    assert result.tracklists == [cached]
    assert result.checks[0]["outcome"] == "productive"
