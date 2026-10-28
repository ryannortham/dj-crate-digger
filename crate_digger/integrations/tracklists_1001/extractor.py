from __future__ import annotations

import re
import sys
import time
from collections.abc import Callable
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any

from bs4 import BeautifulSoup
from bs4.element import Tag
from playwright.sync_api import (
    Browser,
    BrowserContext,
    Error,
    Page,
    Playwright,
    TimeoutError,
    sync_playwright,
)

from crate_digger.app.progress import Progress
from crate_digger.integrations.browser import BrowserConfig, launch
from crate_digger.integrations.tracklists_1001.plugin import Tracklists1001Config
from crate_digger.text.normalise import clean_token
from crate_digger.text.set_titles import djs_from_title, selector_from_title

PLAYS_BADGE = '[title="total tracklist plays"]'
OVERUSE_MESSAGE = (
    "1001tracklists has limited this IP or account due to overuse. "
    "Complete the site's unblock verification before retrying imports."
)
PLAYS_FILLED_JS = f"""() => [...document.querySelectorAll('div.tlpItem {PLAYS_BADGE}')]
    .every(badge => /\\d/.test(badge.textContent))"""


@dataclass(frozen=True)
class Discovery:
    """One track line of a set page; context holds the set title, date, genres, cue and plays."""

    artist: str
    title: str
    source_url: str
    context: dict[str, Any]


@dataclass(frozen=True)
class TracklistSearchResult:
    url: str
    recorded_at: date | None = None


@dataclass
class ExtractionStats:
    productive_artists: int = 0
    artist_checks: list[dict[str, object]] = field(default_factory=list)
    blocked: bool = False
    abort_reason: str = ""


@dataclass
class ExtractionResult:
    discoveries: list[Discovery]
    stats: ExtractionStats


class TracklistsBlockedError(RuntimeError):
    """Raised when 1001tracklists returns a blocking/CAPTCHA page."""


class TracklistsAbortedError(RuntimeError):
    """Raised when extraction should stop but keep collected discoveries."""


class TracklistsTimeoutError(TracklistsAbortedError):
    """A browser read did not finish, without evidence of a challenge or a closed browser."""


class OneThousandOneTracklistsExtractor:
    def __init__(
        self,
        config: Tracklists1001Config,
        artists: list[str],
        playwright_config: BrowserConfig | None = None,
        known_source_urls: set[str] | None = None,
        stop_after: int = 10,
        cached_discoveries: dict[str, list[Discovery]] | None = None,
    ):
        self.config = config
        self.playwright_config = playwright_config or config.browser
        self.progress: Progress | None = None
        self.stop_after = stop_after
        self.cached_discoveries = cached_discoveries or {}
        self.artists = artists
        self.known_source_urls = {
            self._normalise_tracklist_url(url) for url in known_source_urls or set()
        }
        self.config.debug_dir.mkdir(parents=True, exist_ok=True)
        self._page: Page | None = None
        self._search_started = False

    @contextmanager
    def browser_session(self):
        """Reuse one browser and identity throughout a preparation pass."""
        if self._page is not None:
            yield self._page
            return
        with sync_playwright() as playwright:
            browser = self._launch_browser(playwright)
            try:
                page = browser.new_page()
                page.set_default_timeout(int(self.config.page_timeout_seconds * 1000))
                self._page = page
                self._search_started = False
                yield page
            finally:
                self._page = None
                self._search_started = False
                with suppress(Error):
                    browser.close()

    def search(self, progress: Progress | None = None) -> ExtractionResult:
        """Search each artist in order and load their new sets, stopping at enough productive."""
        self.progress = progress
        discoveries: list[Discovery] = []
        stats = ExtractionStats()
        if not self.artists:
            return ExtractionResult(discoveries=discoveries, stats=stats)

        with self.browser_session() as page:
            current_artist = ""
            try:
                for artist in self.artists:
                    current_artist = artist

                    # Stop if we've reached our productivity goal
                    if stats.productive_artists >= self.stop_after:
                        break

                    self._raise_if_closed(page)
                    self._progress(progress, "artist_start", artist=artist)
                    results = self._read_with_retry(
                        lambda artist=artist: self._search_artist(page, artist), progress, artist
                    )
                    self._progress(progress, "search_results", artist=artist, found=len(results))
                    loaded = 0
                    network_sets = 0
                    known = 0
                    old = 0
                    undated = 0
                    for result in results:
                        self._raise_if_closed(page)
                        if (
                            self.config.max_tracklists_per_search is not None
                            and loaded >= self.config.max_tracklists_per_search
                        ):
                            break
                        skip_reason = self._tracklist_result_skip_reason(result)
                        if skip_reason:
                            if skip_reason == "old":
                                old += 1
                            elif skip_reason == "undated":
                                undated += 1
                            self._progress(
                                progress,
                                "set_skipped",
                                artist=artist,
                                url=result.url,
                                reason=skip_reason,
                            )
                            continue
                        if self._skip_known_tracklist(result.url):
                            known += 1
                            self._progress(
                                progress,
                                "set_skipped",
                                artist=artist,
                                url=result.url,
                                reason="known",
                            )
                            continue
                        self._progress(progress, "set_loading", artist=artist, url=result.url)
                        cached = self.cached_discoveries.get(
                            self._normalise_tracklist_url(result.url)
                        )
                        if cached is None and network_sets:
                            self._pause(self.config.delay_between_tracklists_seconds)
                        html = (
                            None
                            if cached is not None
                            else self._read_with_retry(
                                lambda url=result.url: self._load_tracklist(page, url),
                                progress,
                                result.url,
                            )
                        )
                        if cached is None:
                            network_sets += 1
                        if not html and cached is None:
                            self._progress(
                                progress,
                                "set_skipped",
                                artist=artist,
                                url=result.url,
                                reason="no tracks on page",
                            )
                            continue
                        loaded_skip_reason = (
                            self._loaded_tracklist_skip_reason(html) if html else None
                        )
                        if loaded_skip_reason:
                            if loaded_skip_reason == "old":
                                old += 1
                            elif loaded_skip_reason == "undated":
                                undated += 1
                            self._progress(
                                progress,
                                "set_skipped",
                                artist=artist,
                                url=result.url,
                                reason=loaded_skip_reason,
                            )
                            continue
                        parsed = (
                            cached
                            if cached is not None
                            else self.parse_tracklist(
                                html, result.url, max_tracks=self.config.max_tracks_per_tracklist
                            )
                        )
                        # Make the successful load visible to later source searches in this
                        # extractor run before another credited selector can return the same set.
                        self._remember_loaded_tracklist(result.url)
                        tracklist_title = (
                            parsed[0].context.get("tracklist_title", result.url)
                            if parsed
                            else result.url
                        )
                        discoveries.extend(parsed)
                        loaded += 1
                        self._progress(
                            progress,
                            "set_loaded",
                            artist=artist,
                            url=result.url,
                            tracks=len(parsed),
                            title=tracklist_title,
                        )
                    if loaded > 0:
                        stats.productive_artists += 1
                    stats.artist_checks.append(
                        {
                            "artist": artist,
                            "outcome": "productive" if loaded > 0 else "empty",
                            "loaded": loaded,
                            "known": known,
                            "old": old,
                            "undated": undated,
                        }
                    )
                    self._progress(
                        progress,
                        "artist_done",
                        artist=artist,
                        loaded=loaded,
                        known=known,
                        old=old,
                        undated=undated,
                    )
                    current_artist = ""
            except KeyboardInterrupt:
                stats.abort_reason = "interrupted by user"
                self._record_interrupted_artist(
                    stats, current_artist, "aborted", stats.abort_reason
                )
                self._progress(progress, "aborted", reason=stats.abort_reason)
            except TracklistsBlockedError as error:
                stats.blocked = True
                stats.abort_reason = str(error)
                self._record_interrupted_artist(
                    stats, current_artist, "blocked", stats.abort_reason
                )
                self._progress(progress, "blocked", reason=stats.abort_reason)
            except TracklistsAbortedError as error:
                stats.abort_reason = str(error)
                self._record_interrupted_artist(
                    stats, current_artist, "aborted", stats.abort_reason
                )
                self._progress(progress, "aborted", reason=stats.abort_reason)
        return ExtractionResult(discoveries=discoveries, stats=stats)

    @staticmethod
    def _read_with_retry[T](read: Callable[[], T], progress: Progress | None, target: str) -> T:
        try:
            return read()
        except TracklistsTimeoutError as error:
            OneThousandOneTracklistsExtractor._progress(
                progress, "source_retry", target=target, reason=str(error)
            )
            OneThousandOneTracklistsExtractor._pause(2.0)
            return read()

    @staticmethod
    def _pause(seconds: float) -> None:
        """Respect request pacing; browser interaction is handled by Camoufox."""
        if seconds > 0:
            time.sleep(seconds)

    @staticmethod
    def _record_interrupted_artist(
        stats: ExtractionStats, artist: str, outcome: str, message: str
    ) -> None:
        if not artist:
            return
        if any(check.get("artist") == artist for check in stats.artist_checks):
            return
        stats.artist_checks.append(
            {
                "artist": artist,
                "outcome": outcome,
                "loaded": 0,
                "known": 0,
                "old": 0,
                "undated": 0,
                "message": message,
            }
        )

    @staticmethod
    def _progress(
        progress: Progress | None,
        event: str,
        **payload: object,
    ) -> None:
        if progress:
            progress(event, payload)

    @staticmethod
    def _raise_if_closed(page: Page) -> None:
        if page.is_closed():
            raise TracklistsAbortedError("browser page was closed")

    def _launch_browser(self, playwright: Playwright) -> Browser | BrowserContext:
        return launch(playwright, self.playwright_config, self.config.user_data_dir)

    def check_connection(self) -> None:
        """Check the home page with the same browser and challenge detection as discovery."""
        with self.browser_session() as page:
            response = page.goto("https://www.1001tracklists.com/", wait_until="domcontentloaded")
            cleared = self._detect_block(page, "connection-check")
            if response is None or (not response.ok and not cleared):
                raise TracklistsAbortedError("1001tracklists did not return a successful page")

    def load(self, url: str) -> str | None:
        """Load one tracklist page in its own browser, retrying an incomplete read once."""
        with self.browser_session() as page:
            return self._read_with_retry(lambda: self._load_tracklist(page, url), None, url)

    def _search_artist(self, page: Page, artist: str) -> list[TracklistSearchResult]:
        try:
            if self._search_started:
                self._pause(self.config.delay_between_artists_seconds)
            if not self._search_started or not page.locator("#sBoxInput").count():
                page.goto("https://www.1001tracklists.com/", wait_until="domcontentloaded")
                self._search_started = True
            self._detect_block(page, f"search-start-{artist}")

            # Fail fast if the search box is still not present (e.g. undetected block)
            try:
                page.locator("#sBoxSel").select_option("9", timeout=5000)
            except TimeoutError:
                self._save_debug(page, f"search-start-timeout-{artist}")
                self._detect_block(page, f"search-start-timeout-{artist}")
                # If detect_block didn't raise, the page changed or loaded late. Try again.
                page.locator("#sBoxSel").select_option("9", timeout=5000)

            search = page.locator("#sBoxInput")
            search.fill(artist)
            timeout_ms = int(self.config.page_timeout_seconds * 1000)
            with page.expect_navigation(wait_until="domcontentloaded", timeout=timeout_ms):
                search.press("Enter")
            self._detect_block(page, f"search-results-{artist}")
            content = page.content()
            if "returns nothing!" in content.lower():
                return []

            soup = BeautifulSoup(content, "lxml")
            main_content = soup.find(id="csMiddle")
            if main_content is None:
                self._save_debug(page, f"incomplete-search-{artist}")
                raise TracklistsTimeoutError("1001tracklists search results did not load")
            results = self._tracklist_links(BeautifulSoup(str(main_content), "lxml"), artist)
            if not results:
                self._save_debug(page, f"empty-search-{artist}")
            return results
        except TracklistsBlockedError:
            raise
        except TimeoutError as error:
            self._raise_if_closed(page)
            content, title, url = self._page_state(page)
            if self._looks_blocked(content, title, url):
                self._detect_block(page, f"failed-search-{artist}")
            self._save_debug(page, f"failed-search-{artist}")
            raise TracklistsTimeoutError(f"1001tracklists search timed out for {artist}") from error
        except Error as error:
            self._save_debug(page, f"failed-search-{artist}")
            raise TracklistsAbortedError("1001tracklists search browser is unavailable") from error

    def _load_tracklist(self, page: Page, url: str) -> str | None:
        try:
            page.goto(url, wait_until="domcontentloaded")
            self._detect_block(page, self._safe_name(url))
            try:
                page.wait_for_selector("div.tlpItem", timeout=10_000)
            except TimeoutError:
                self._detect_block(page, self._safe_name(url))
                self._save_debug(page, f"no-tracks-{self._safe_name(url)}")
                raise
            # The page script fills play counts after the rows render; keep whatever filled.
            with suppress(TimeoutError):
                page.wait_for_function(PLAYS_FILLED_JS, timeout=5_000)
            return page.content()
        except TracklistsBlockedError:
            raise
        except TimeoutError as error:
            self._raise_if_closed(page)
            content, title, current_url = self._page_state(page)
            if self._looks_blocked(content, title, current_url):
                self._detect_block(page, self._safe_name(url))
            self._save_debug(page, f"timeout-tracklist-{self._safe_name(url)}")
            raise TracklistsTimeoutError(f"1001tracklists set page timed out: {url}") from error
        except Error as error:
            self._save_debug(page, f"blocked-tracklist-{self._safe_name(url)}")
            raise TracklistsAbortedError("1001tracklists set browser is unavailable") from error

    def _detect_block(self, page: Page, name: str) -> bool:
        """Allow automatic verification to finish, then report any persistent challenge."""
        content, title, url = self._page_state(page)

        is_blocked = self._looks_blocked(content, title, url)
        is_usable = self._looks_usable(content)

        if self._is_overuse_limit(content):
            self._save_debug(page, f"limited-{name}")
            raise TracklistsBlockedError(OVERUSE_MESSAGE)

        if not is_blocked:
            if is_usable:
                return False
            self._save_debug(page, f"incomplete-{name}")
            raise TracklistsTimeoutError("1001tracklists returned an incomplete page")

        self._save_debug(page, f"blocked-{name}")
        if self.config.challenge_wait_timeout_seconds:
            self._progress(
                self.progress,
                "source_challenge_wait",
                seconds=self.config.challenge_wait_timeout_seconds,
                url=url,
            )
            if self._wait_for_challenge(page):
                self._progress(self.progress, "source_challenge_cleared", url=page.url)
                return True
            self._save_debug(page, f"still-blocked-{name}")
        if self.config.pause_for_captcha:
            self._wait_for_manual_captcha(page, name)
            content, title, url = self._page_state(page)
            if not self._looks_blocked(content, title, url) and self._looks_usable(content):
                return True
            self._save_debug(page, f"still-blocked-{name}")
        raise TracklistsBlockedError(f"1001tracklists blocked browser page: {page.url}")

    def _wait_for_challenge(self, page: Page) -> bool:
        """Pump browser events until a usable page arrives or the fixed deadline expires."""
        deadline = time.monotonic() + self.config.challenge_wait_timeout_seconds
        while (remaining := deadline - time.monotonic()) > 0:
            self._raise_if_closed(page)
            try:
                content, title, url = self._page_state(page)
            except TracklistsBlockedError:
                # Reading the DOM can race the challenge's automatic navigation.
                pass
            else:
                if self._is_overuse_limit(content):
                    self._save_debug(page, "limited-verification")
                    raise TracklistsBlockedError(OVERUSE_MESSAGE)
                if not self._looks_blocked(content, title, url) and self._looks_usable(content):
                    return True
            page.wait_for_timeout(min(250, remaining * 1000))
        return False

    @staticmethod
    def _is_overuse_limit(content: str) -> bool:
        text = BeautifulSoup(content, "lxml").get_text(" ", strip=True).lower()
        return "your ip or guest/user account has been limited due to overuse" in text

    def _wait_for_manual_captcha(self, page: Page, name: str) -> None:
        if not sys.stdin.isatty():
            raise TracklistsBlockedError("Cannot pause for CAPTCHA in non-interactive environment")

        deadline = time.monotonic() + self.config.captcha_wait_timeout_seconds
        while time.monotonic() < deadline:
            print("\n🚨 1001tracklists bot detection triggered! 🚨")
            print("1. Please complete the captcha/check in the opened browser.")
            print("2. Press [Enter] here once the page loads, OR type 's' to skip extraction.")

            choice = input("> ").strip().lower()
            if choice == "s":
                raise TracklistsAbortedError("Manual extraction skip requested by user")

            if page.is_closed():
                raise TracklistsBlockedError("Browser page was closed during manual check")
            with suppress(TimeoutError, Error):
                page.wait_for_load_state("domcontentloaded", timeout=10_000)
            content, title, url = self._page_state(page)
            if self._looks_usable(content) or not self._looks_blocked(content, title, url):
                return
            self._save_debug(page, f"captcha-retry-{name}")
            print("The page still looks blocked; try again in the browser.")

    @staticmethod
    def _page_state(page: Page) -> tuple[str, str, str]:
        try:
            return page.content(), page.title(), page.url
        except Error as error:
            raise TracklistsBlockedError("Browser page is unavailable") from error

    @staticmethod
    def _looks_usable(content: str) -> bool:
        soup = BeautifulSoup(content, "lxml")
        return soup.select_one('#sBoxInput, .tlpItem, a[href*="/tracklist/"]') is not None

    @staticmethod
    def _looks_blocked(content: str, title: str, url: str = "") -> bool:
        soup = BeautifulSoup(content, "lxml")
        if soup.select_one(
            '.cf-turnstile, #turnstile-container, iframe[src*="challenges.cloudflare.com"], '
            'iframe[src*="recaptcha"], .g-recaptcha, input[name="captcha"]'
        ):
            return True
        for node in soup.select("script, style, template, noscript"):
            node.decompose()
        text = soup.get_text(" ", strip=True).lower()
        blocked_terms = (
            "error 403",
            "access denied",
            "checking your browser",
            "just a moment",
            "verify you are human",
            "attention required",
            "security check",
        )
        if "captcha=1" in url.lower():
            return True
        # Set titles and scripts can mention verification without being an interstitial.
        if soup.select_one(".tlpItem"):
            return False
        return any(term in text or term in title.lower() for term in blocked_terms)

    def _save_debug(self, page: Page, name: str) -> None:
        if not self.config.save_debug_artifacts:
            return
        safe = self._safe_name(name)
        html_path = self.config.debug_dir / f"{safe}.html"
        png_path = self.config.debug_dir / f"{safe}.png"
        with suppress(Exception):
            html_path.write_text(page.content(), encoding="utf-8")
        with suppress(Exception):
            page.screenshot(path=str(png_path), full_page=True)

    @staticmethod
    def _safe_name(value: str) -> str:
        return re.sub(r"[^a-zA-Z0-9_.-]+", "-", value).strip("-")[:120] or "page"

    def _tracklist_links(
        self, soup: BeautifulSoup, artist: str | None = None
    ) -> list[TracklistSearchResult]:
        results: list[TracklistSearchResult] = []
        seen_urls: set[str] = set()
        for anchor in soup.find_all("a", href=True):
            href = str(anchor["href"])
            if "/tracklist/" not in href:
                continue
            if href.startswith("/"):
                href = f"https://www.1001tracklists.com{href}"
            if not href.startswith("https://www.1001tracklists.com") or href in seen_urls:
                continue
            if artist:
                title = anchor.get_text(" ", strip=True) or str(anchor.get("title", ""))
                selectors = [selector_from_title(title) or "", *djs_from_title(title)]
                if clean_token(artist) not in {clean_token(name) for name in selectors}:
                    continue
            seen_urls.add(href)
            context_text = " ".join(
                part
                for part in [
                    anchor.get_text(" ", strip=True),
                    anchor.parent.get_text(" ", strip=True) if anchor.parent else "",
                ]
                if part
            )
            results.append(
                TracklistSearchResult(
                    url=href,
                    recorded_at=self._date_from_text(f"{href} {context_text}"),
                )
            )
        return results

    def _tracklist_result_skip_reason(self, result: TracklistSearchResult) -> str | None:
        if self._date_is_too_old(result.recorded_at):
            return "old"
        if self.config.skip_undated_tracklists and result.recorded_at is None:
            return "undated"
        return None

    def _skip_known_tracklist(self, url: str) -> bool:
        return (
            self.config.skip_known_tracklists
            and self._normalise_tracklist_url(url) in self.known_source_urls
        )

    def _remember_loaded_tracklist(self, url: str) -> None:
        self.known_source_urls.add(self._normalise_tracklist_url(url))

    @staticmethod
    def _normalise_tracklist_url(url: str) -> str:
        from crate_digger.integrations.tracklists_1001.urls import canonical_url

        return canonical_url(url)

    def _loaded_tracklist_skip_reason(self, html: str) -> str | None:
        soup = BeautifulSoup(html, "lxml")
        recorded_at = self._date_from_text(" ".join(self._tracklist_date_sources(soup)))
        if self._date_is_too_old(recorded_at):
            return "old"
        if self.config.skip_undated_tracklists and recorded_at is None:
            return "undated"
        return None

    def _date_is_too_old(self, recorded_at: date | None) -> bool:
        if recorded_at is None:
            return False
        cutoff = datetime.now(UTC).date() - timedelta(days=self.config.max_tracklist_age_days)
        return recorded_at < cutoff

    @staticmethod
    def _date_from_text(value: str) -> date | None:
        patterns = (
            (r"\b(20\d{2})-(\d{2})-(\d{2})\b", "%Y-%m-%d"),
            (r"\b(\d{2})-(\d{2})-(20\d{2})\b", "%d-%m-%Y"),
            (r"\b(\d{1,2})/(\d{1,2})/(20\d{2})\b", "%d/%m/%Y"),
        )
        for pattern, fmt in patterns:
            match = re.search(pattern, value)
            if not match:
                continue
            try:
                return datetime.strptime(match.group(0), fmt).date()
            except ValueError:
                continue
        month_match = re.search(
            r"\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{1,2},\s+20\d{2}\b",
            value,
            re.I,
        )
        if month_match:
            for fmt in ("%B %d, %Y", "%b %d, %Y"):
                try:
                    return datetime.strptime(month_match.group(0), fmt).date()
                except ValueError:
                    continue
        return None

    @staticmethod
    def _tracklist_date_sources(soup: BeautifulSoup) -> list[str]:
        sources: list[str] = []
        if soup.title and soup.title.text:
            sources.append(soup.title.text)
        for selector in (
            'meta[name="dcterms.created"]',
            'meta[property="og:title"]',
            'meta[property="og:url"]',
            'link[rel="canonical"]',
        ):
            node = soup.select_one(selector)
            if not node:
                continue
            for attr in ("content", "href"):
                value = node.get(attr)
                if value:
                    sources.append(str(value))
        recorded_at = OneThousandOneTracklistsExtractor._recording_date(soup)
        if recorded_at:
            sources.append(recorded_at)
        return sources

    @staticmethod
    def parse_tracklist(html: str, url: str, max_tracks: int | None = None) -> list[Discovery]:
        soup = BeautifulSoup(html, "lxml")
        title = soup.title.text.strip() if soup.title and soup.title.text else url
        genres = OneThousandOneTracklistsExtractor._genres(soup)
        recorded_at = OneThousandOneTracklistsExtractor._recording_date(soup)
        discoveries: list[Discovery] = []

        for item in soup.find_all("div", class_="tlpItem")[:max_tracks]:
            if not isinstance(item, Tag):
                continue
            value = item.find("span", class_="trackValue")
            if not value:
                continue
            full_title = value.get_text(" ", strip=True).replace("\xa0", " ")
            if " - " not in full_title:
                continue
            artist, track_title = full_title.split(" - ", maxsplit=1)

            # Remove extra whitespace inside brackets
            track_title = re.sub(r"\(\s+", "(", track_title)
            track_title = re.sub(r"\s+\)", ")", track_title)
            cue = ""
            cue_node = item.find("div", class_="cueValueField")
            if cue_node:
                cue = cue_node.get_text(" ", strip=True)
            discoveries.append(
                Discovery(
                    artist=artist,
                    title=track_title,
                    source_url=url,
                    context={
                        "tracklist_title": title,
                        "recorded_at": recorded_at,
                        "cue": cue,
                        "genres": genres,
                        "plays": OneThousandOneTracklistsExtractor._plays(item),
                        "soundcloud_ref": OneThousandOneTracklistsExtractor._soundcloud_ref(item),
                    },
                )
            )
        return discoveries

    @staticmethod
    def _soundcloud_ref(item: Tag) -> str | None:
        """Read the media control's item ID, without executing its JavaScript."""
        for node in item.find_all(True):
            for value in node.attrs.values():
                for attribute in value if isinstance(value, list) else [value]:
                    match = re.search(r"MediaViewer\s*\(([^)]*)\)", str(attribute), re.I)
                    if not match:
                        continue
                    numbers = re.findall(r"\d+", match.group(1))
                    if len(numbers) >= 3 and numbers[0] == "5" and numbers[2] == "10":
                        return numbers[1]
        return None

    @staticmethod
    def _plays(item: Tag) -> int | None:
        """The track's play count across all 1001tracklists sets; unreleased IDs have none."""
        badge = item.select_one(PLAYS_BADGE)
        text = badge.get_text(strip=True).replace(",", "") if badge else ""
        return int(text) if text.isdigit() else None

    @staticmethod
    def _genres(soup: BeautifulSoup) -> list[str]:
        node = soup.find("td", id="tl_music_styles")
        if not node:
            return []
        return [part.strip() for part in node.get_text(" ", strip=True).split(",") if part.strip()]

    @staticmethod
    def _recording_date(soup: BeautifulSoup) -> str | None:
        node = soup.find("span", title="tracklist recording date")
        if not node:
            return None
        parent = node.parent.parent if node.parent and node.parent.parent else None
        if not parent:
            return None
        cells = parent.select("td")
        return cells[1].get_text(" ", strip=True) if len(cells) > 1 else None
