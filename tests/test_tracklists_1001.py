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


def test_normal_page_verification_scripts_do_not_trigger_challenge_wait() -> None:
    html = (
        HTML
        + """
    <script>const captcha = 'https://challenges.cloudflare.com/turnstile/v0/api.js';</script>
    <!-- cloudflare security check -->
    <template><div>Verify you are human</div></template>
    """
    )
    assert not OneThousandOneTracklistsExtractor._looks_blocked(html, "DJ Example @ Warehouse")
    assert not OneThousandOneTracklistsExtractor._looks_blocked(
        '<input id="sBoxInput">' + html[html.index("<script>") :], "Search"
    )


def test_challenge_script_references_are_not_usable_page_content() -> None:
    assert not OneThousandOneTracklistsExtractor._looks_usable(
        '<script>const selectors = ["tlpItem", "/tracklist/"];</script>'
    )


@pytest.mark.parametrize("message", ["Access denied", "Checking your browser", "Just a moment"])
def test_verification_interstitial_text_is_blocked(message: str) -> None:
    assert OneThousandOneTracklistsExtractor._looks_blocked(f"<h1>{message}</h1>", message)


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

    monkeypatch.setattr(OneThousandOneTracklistsExtractor, "_pause", delays.append)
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

    monkeypatch.setattr(OneThousandOneTracklistsExtractor, "_pause", lambda _: None)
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
        extractor(save_debug_artifacts=False, challenge_wait_timeout_seconds=0)._search_artist(
            Page(), "Layton Giordani"
        )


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


def test_challenge_page_ends_search_as_blocked_without_input(monkeypatch) -> None:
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
    monkeypatch.setattr(
        OneThousandOneTracklistsExtractor, "_launch_browser", lambda self, pw: Browser()
    )
    monkeypatch.setattr("builtins.input", no_input)
    config = Tracklists1001Config(
        save_debug_artifacts=False,
        delay_between_artists_seconds=0,
        challenge_wait_timeout_seconds=0,
    )

    result = OneThousandOneTracklistsExtractor(config, ["Search target"]).search()

    assert result.stats.blocked
    assert [check["outcome"] for check in result.stats.artist_checks] == ["blocked"]


@pytest.mark.parametrize("final_html,clears", [(HTML, True), ("<html></html>", False)])
def test_automatic_challenge_wait_requires_usable_content(monkeypatch, final_html, clears):
    clock, events = [0.0], []

    class Page:
        url = "https://www.1001tracklists.com/tracklist/test/set.html"

        def is_closed(self):
            return False

        def content(self):
            return '<div class="cf-turnstile"></div>' if clock[0] < 0.5 else final_html

        def title(self):
            return "1001tracklists"

        def wait_for_timeout(self, milliseconds):
            clock[0] += milliseconds / 1000

    monkeypatch.setattr(tracklists_1001.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr("builtins.input", lambda *_: pytest.fail("Headless must never prompt"))
    loader = extractor(save_debug_artifacts=False, challenge_wait_timeout_seconds=0.75)
    loader.progress = lambda event, payload: events.append(event)
    if clears:
        assert loader._detect_block(Page(), "set") is True
        assert clock[0] == 0.5
        assert events == ["source_challenge_wait", "source_challenge_cleared"]
    else:
        with pytest.raises(TracklistsBlockedError):
            loader._detect_block(Page(), "set")
        assert clock[0] == 0.75
        assert events == ["source_challenge_wait"]


@pytest.mark.parametrize("closed", [False, True])
def test_challenge_wait_handles_navigation_races_and_aborts_closed_pages(monkeypatch, closed):
    clock = [0.0]

    class Page:
        url = "https://www.1001tracklists.com/tracklist/test/set.html"

        def is_closed(self):
            return closed and clock[0] >= 0.25

        def content(self):
            if clock[0] == 0:
                return '<div class="cf-turnstile"></div>'
            if clock[0] < 0.5:
                raise tracklists_1001.Error("Execution context was destroyed during navigation")
            return HTML

        def title(self):
            return "1001tracklists"

        def wait_for_timeout(self, milliseconds):
            clock[0] += milliseconds / 1000

    monkeypatch.setattr(tracklists_1001.time, "monotonic", lambda: clock[0])
    loader = extractor(save_debug_artifacts=False, challenge_wait_timeout_seconds=1)
    if closed:
        with pytest.raises(TracklistsAbortedError, match="closed"):
            loader._detect_block(Page(), "set")
    else:
        assert loader._detect_block(Page(), "set") is True
    assert clock[0] < 1


def test_persistent_challenge_wait_has_a_fixed_deadline_before_manual_fallback(monkeypatch):
    clock, manual = [0.0], []

    class Page:
        url = "https://www.1001tracklists.com/"

        def is_closed(self):
            return False

        def content(self):
            return HTML if manual else '<div class="cf-turnstile"></div>'

        def title(self):
            return "1001tracklists"

        def wait_for_timeout(self, milliseconds):
            clock[0] += milliseconds / 1000

    monkeypatch.setattr(tracklists_1001.time, "monotonic", lambda: clock[0])
    loader = extractor(
        save_debug_artifacts=False, challenge_wait_timeout_seconds=0.6, pause_for_captcha=True
    )
    monkeypatch.setattr(loader, "_wait_for_manual_captcha", lambda *_: manual.append(clock[0]))
    assert loader._detect_block(Page(), "home") is True
    assert manual == [0.6]


def test_challenge_redirect_can_complete_after_an_initial_http_403(browser_page):
    page = browser_page

    def route(request):
        if request.request.url.endswith("/ready"):
            request.fulfill(body=HTML + '<input id="sBoxInput">', content_type="text/html")
        else:
            request.fulfill(
                status=403,
                content_type="text/html",
                body="""<div class="cf-turnstile"></div>
                <script>setTimeout(() => location.href='/ready', 300)</script>""",
            )

    page.route("**/*", route)
    loader = extractor(save_debug_artifacts=False, challenge_wait_timeout_seconds=2)
    html = loader._load_tracklist(page, "https://www.1001tracklists.com/test")
    assert len(loader.parse_tracklist(html, page.url)) == 1
    assert page.url == "https://www.1001tracklists.com/ready"


@pytest.mark.parametrize("redirect", [True, False])
def test_connection_requires_challenge_clearance_after_http_403(monkeypatch, redirect):
    from contextlib import nullcontext
    from types import SimpleNamespace

    class Page:
        url = ""

        def goto(self, url, *, wait_until):
            assert url == "https://www.1001tracklists.com/"
            assert wait_until == "domcontentloaded"
            self.url = url
            return SimpleNamespace(ok=False, status=403)

        def is_closed(self):
            return False

        def content(self):
            if redirect and not self.url.endswith("/ready"):
                return '<div class="cf-turnstile"></div>'
            return '<input id="sBoxInput">'

        def title(self):
            return ""

        def wait_for_timeout(self, milliseconds):
            self.url += "ready"

    page = Page()
    loader = extractor(save_debug_artifacts=False, challenge_wait_timeout_seconds=2)
    monkeypatch.setattr(loader, "browser_session", lambda: nullcontext(page))
    if redirect:
        loader.check_connection()
        assert page.url == "https://www.1001tracklists.com/ready"
    else:
        with pytest.raises(TracklistsAbortedError, match="successful page"):
            loader.check_connection()


@pytest.mark.parametrize("seconds", [-1, 61, float("inf"), float("nan")])
def test_challenge_wait_configuration_is_bounded(seconds):
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        Tracklists1001Config(challenge_wait_timeout_seconds=seconds)


@pytest.mark.parametrize("persistent", [False, True])
def test_camoufox_launch_uses_native_identity_and_a_separate_profile(
    tmp_path, monkeypatch, persistent
):
    from types import SimpleNamespace

    from crate_digger.integrations.browser import BrowserConfig, launch

    calls = []
    monkeypatch.setattr("camoufox.pkgman.installed_verstr", lambda: "156.0.1-test")
    browser = object()
    monkeypatch.setattr(
        "camoufox.fingerprints.get_random_preset",
        lambda **_: {"navigator": {"userAgent": "Firefox test identity"}},
    )
    monkeypatch.setattr("camoufox.NewBrowser", lambda pw, **kwargs: calls.append(kwargs) or browser)
    profile = tmp_path / "profile" if persistent else None
    if profile:
        profile.mkdir()
        (profile / "chromium-marker").write_text("keep")
    assert launch(SimpleNamespace(), BrowserConfig(), profile) is browser
    assert calls[0]["headless"] is True
    assert calls[0]["os"] in {"macos", "linux", "windows"}
    assert "user_agent" not in calls[0]
    assert "fingerprint" not in calls[0]
    assert "i_know_what_im_doing" not in calls[0]
    assert calls[0]["enable_cache"] is True
    if persistent:
        assert calls[0]["persistent_context"] is True
        assert calls[0]["user_data_dir"] == str(profile / "camoufox")
        assert (profile / "chromium-marker").read_text() == "keep"
    else:
        assert "persistent_context" not in calls[0]
        assert "user_data_dir" not in calls[0]


@pytest.mark.parametrize("platform", ["Darwin", "Linux", "Windows"])
@pytest.mark.parametrize("headless", [False, True])
def test_headless_mac_browser_keeps_select_menus_off_the_desktop(monkeypatch, platform, headless):
    from types import SimpleNamespace

    from crate_digger.integrations.browser import BrowserConfig, launch

    launches = []
    monkeypatch.setattr("crate_digger.integrations.browser.system", lambda: platform)
    monkeypatch.setattr("camoufox.NewBrowser", lambda _, **kwargs: launches.append(kwargs))
    launch(SimpleNamespace(), BrowserConfig(headless=headless), None)
    if platform == "Darwin" and headless:
        assert launches[0]["firefox_user_prefs"] == {"widget.macos.allow-native-select": False}
    else:
        assert "firefox_user_prefs" not in launches[0]
    assert launches[0]["headless"] is headless


def test_saved_profile_keeps_one_builtin_preset_across_restarts(tmp_path, monkeypatch):
    import json
    from types import SimpleNamespace

    from crate_digger.integrations.browser import BrowserConfig, launch

    generated, launches = [], []
    monkeypatch.setattr("camoufox.pkgman.installed_verstr", lambda: "156.0.1-test")

    def generate(**kwargs):
        generated.append(kwargs)
        return {"navigator": {"userAgent": "Firefox test identity"}, "screen": {"width": 1920}}

    monkeypatch.setenv("CRATE_DIGGER_OPENAI_API_KEY", "must-not-enter-browser-identity")
    monkeypatch.setattr("camoufox.fingerprints.get_random_preset", generate)
    monkeypatch.setattr("camoufox.NewBrowser", lambda _, **kwargs: launches.append(kwargs))
    for _ in range(2):
        launch(SimpleNamespace(), BrowserConfig(), tmp_path)
    assert len(generated) == 1
    assert launches[0]["fingerprint_preset"] == launches[1]["fingerprint_preset"]
    saved = (tmp_path / "camoufox" / "identity.json").read_text()
    assert json.loads(saved)["preset"] == launches[0]["fingerprint_preset"]
    assert "must-not-enter-browser-identity" not in saved


def test_overuse_limit_stops_immediately_without_automatic_wait_or_input(monkeypatch):
    class Page:
        url = "https://www.1001tracklists.com/info/unblock_ip.html"

        def content(self):
            return "<p>Your IP or guest/user account has been limited due to overuse.</p>"

        def title(self):
            return "1001tracklists"

        def wait_for_timeout(self, _):
            pytest.fail("A hard overuse limit cannot clear automatically")

    monkeypatch.setattr("builtins.input", lambda *_: pytest.fail("Headless must not prompt"))
    with pytest.raises(TracklistsBlockedError, match="due to overuse.*unblock verification"):
        extractor(save_debug_artifacts=False)._detect_block(Page(), "search")


def test_preparation_session_reuses_browser_and_searches_from_the_current_page(
    browser_page, monkeypatch
):
    from types import SimpleNamespace
    from urllib.parse import parse_qs, urlsplit

    page = browser_page
    calls = {"launch": 0, "home": 0, "close": 0}
    pauses = []
    form = """<form action="/search"><select id="sBoxSel"><option value="9">Sets</option>
    </select><input id="sBoxInput" name="person"></form>"""

    def route(request):
        url = urlsplit(request.request.url)
        if url.path == "/":
            calls["home"] += 1
            body = form
        elif url.path == "/search":
            name = parse_qs(url.query)["person"][0]
            body = (
                form
                + '<div id="csMiddle">'
                + "".join(
                    f'<a href="/tracklist/{name}/set-{index}.html">{name} @ Venue</a>'
                    for index in (1, 2)
                )
                + "</div>"
            )
        else:
            body = form + HTML
        request.fulfill(body=body, content_type="text/html")

    def close():
        calls["close"] += 1

    def launch(*_):
        calls["launch"] += 1
        return SimpleNamespace(new_page=lambda: page, close=close)

    @contextmanager
    def playwright():
        yield None

    page.route("**/*", route)
    monkeypatch.setattr(tracklists_1001, "sync_playwright", playwright)
    monkeypatch.setattr(OneThousandOneTracklistsExtractor, "_launch_browser", launch)
    monkeypatch.setattr(OneThousandOneTracklistsExtractor, "_pause", pauses.append)
    source = Tracklists1001(
        Tracklists1001Config(
            delay_between_artists_seconds=3,
            delay_between_tracklists_seconds=5,
        )
    )
    with source.prepare_session():
        assert len(source.prepare("First", set(), {}).tracklists) == 2
        assert len(source.prepare("Second", set(), {}).tracklists) == 2
        assert calls["close"] == 0
    assert calls == {"launch": 1, "home": 1, "close": 1}
    assert pauses == [5, 3, 5]


def test_empty_preparation_session_does_not_launch_a_browser(monkeypatch):
    monkeypatch.setattr(
        OneThousandOneTracklistsExtractor,
        "_launch_browser",
        lambda *_: pytest.fail("Cached preparation does not need a browser"),
    )
    source = Tracklists1001(Tracklists1001Config())
    with source.prepare_session():
        pass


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
