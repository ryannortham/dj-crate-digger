from __future__ import annotations

import random
import re
import sys
import time
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import cast
from urllib.parse import unquote, urlparse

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
from playwright_stealth import Stealth

from crate_digger.config import PlaywrightConfig, Tracklists1001Config
from crate_digger.extractors.base import BaseExtractor
from crate_digger.models import Discovery

PLAYS_BADGE = '[title="total tracklist plays"]'
PLAYS_FILLED_JS = f"""() => [...document.querySelectorAll('div.tlpItem {PLAYS_BADGE}')]
    .every(badge => /\\d/.test(badge.textContent))"""


@dataclass(frozen=True)
class TracklistSearchResult:
    url: str
    recorded_at: date | None = None


@dataclass
class ExtractionStats:
    searched_artists: int = 0
    cooled_down_artists: int = 0
    productive_artists: int = 0
    skipped_known_sets: int = 0
    skipped_old_sets: int = 0
    skipped_undated_sets: int = 0
    loaded_sets: int = 0
    artist_checks: list[dict[str, object]] | None = None
    aborted: bool = False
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


class OneThousandOneTracklistsExtractor(BaseExtractor):
    source = "1001tracklists"

    def __init__(
        self,
        config: Tracklists1001Config,
        anchor_artists: list[str],
        playwright_config: PlaywrightConfig | None = None,
        known_source_urls: set[str] | None = None,
    ):
        self.config = config
        self.playwright_config = playwright_config or PlaywrightConfig()
        self.anchor_artists = anchor_artists
        self.known_source_urls = {
            self._normalise_tracklist_url(url) for url in known_source_urls or set()
        }
        self.config.debug_dir.mkdir(parents=True, exist_ok=True)

    def extract(self) -> list[Discovery]:
        return self.extract_with_stats().discoveries

    def extract_with_stats(
        self, progress: Callable[[str, dict[str, object]], None] | None = None
    ) -> ExtractionResult:
        discoveries: list[Discovery] = []
        stats = ExtractionStats(artist_checks=[])
        if not self.anchor_artists:
            return ExtractionResult(discoveries=discoveries, stats=stats)

        with sync_playwright() as playwright:
            browser_or_context = self._launch_browser(playwright)
            page = browser_or_context.new_page()
            Stealth().apply_stealth_sync(page)
            page.set_default_timeout(int(self.config.page_timeout_seconds * 1000))
            current_artist = ""
            try:
                for artist in self.anchor_artists:
                    current_artist = artist

                    # Stop if we've reached our productivity goal
                    if stats.productive_artists >= self.config.max_anchor_artists:
                        break

                    self._raise_if_closed(page)
                    stats.searched_artists += 1
                    self._progress(progress, "artist_start", artist=artist, stats=stats)
                    results = self._search_artist(page, artist)
                    self._progress(progress, "search_results", artist=artist, found=len(results))
                    loaded = 0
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
                            self._count_skip(stats, skip_reason)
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
                                stats=stats,
                            )
                            continue
                        if self._skip_known_tracklist(result.url):
                            stats.skipped_known_sets += 1
                            known += 1
                            self._progress(
                                progress,
                                "set_skipped",
                                artist=artist,
                                url=result.url,
                                reason="known",
                                stats=stats,
                            )
                            continue
                        self._progress(progress, "set_loading", artist=artist, url=result.url)
                        html = self._load_tracklist(page, result.url)
                        if not html:
                            self._progress(
                                progress,
                                "set_skipped",
                                artist=artist,
                                url=result.url,
                                reason="no tracks on page",
                                stats=stats,
                            )
                            continue
                        loaded_skip_reason = self._loaded_tracklist_skip_reason(html)
                        if loaded_skip_reason:
                            self._count_skip(stats, loaded_skip_reason)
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
                                stats=stats,
                            )
                            continue
                        parsed = self.parse_tracklist(
                            html, result.url, max_tracks=self.config.max_tracks_per_tracklist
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
                        stats.loaded_sets += 1
                        self._progress(
                            progress,
                            "set_loaded",
                            artist=artist,
                            url=result.url,
                            tracks=len(parsed),
                            title=tracklist_title,
                            stats=stats,
                        )
                        self._jittered_sleep(self.config.delay_between_tracklists_seconds)
                    if loaded > 0:
                        stats.productive_artists += 1
                    if stats.artist_checks is not None:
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
                        stats=stats,
                    )
                    current_artist = ""
                    self._jittered_sleep(self.config.delay_between_artists_seconds)
            except KeyboardInterrupt:
                stats.aborted = True
                stats.abort_reason = "interrupted by user"
                self._record_interrupted_artist(
                    stats, current_artist, "aborted", stats.abort_reason
                )
                self._progress(progress, "aborted", reason=stats.abort_reason, stats=stats)
            except TracklistsBlockedError as error:
                stats.aborted = True
                stats.blocked = True
                stats.abort_reason = str(error)
                self._record_interrupted_artist(
                    stats, current_artist, "blocked", stats.abort_reason
                )
                self._progress(progress, "blocked", reason=stats.abort_reason, stats=stats)
            except TracklistsAbortedError as error:
                stats.aborted = True
                stats.abort_reason = str(error)
                self._record_interrupted_artist(
                    stats, current_artist, "aborted", stats.abort_reason
                )
                self._progress(progress, "aborted", reason=stats.abort_reason, stats=stats)
            finally:
                with suppress(Error):
                    browser_or_context.close()
        return ExtractionResult(discoveries=discoveries, stats=stats)

    @staticmethod
    def _jittered_sleep(base_seconds: float) -> None:
        """Sleep for the base amount of time, plus or minus up to 25%."""
        if base_seconds <= 0:
            return
        jitter = base_seconds * 0.25
        sleep_time = base_seconds + random.uniform(-jitter, jitter)
        time.sleep(sleep_time)

    @staticmethod
    def _record_interrupted_artist(
        stats: ExtractionStats, artist: str, outcome: str, message: str
    ) -> None:
        if not artist or stats.artist_checks is None:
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
        progress: Callable[[str, dict[str, object]], None] | None,
        event: str,
        **payload: object,
    ) -> None:
        if progress:
            progress(event, payload)

    @staticmethod
    def _raise_if_closed(page: Page) -> None:
        if page.is_closed():
            raise TracklistsAbortedError("browser page was closed")

    @staticmethod
    def _count_skip(stats: ExtractionStats, reason: str) -> None:
        if reason == "old":
            stats.skipped_old_sets += 1
        elif reason == "undated":
            stats.skipped_undated_sets += 1

    def _launch_browser(self, playwright: Playwright) -> Browser | BrowserContext:
        browser_type = getattr(playwright, self.playwright_config.browser)
        if self.config.user_data_dir:
            self.config.user_data_dir.mkdir(parents=True, exist_ok=True)
            return cast(
                Browser | BrowserContext,
                browser_type.launch_persistent_context(
                    str(self.config.user_data_dir),
                    headless=self.playwright_config.headless,
                    slow_mo=self.playwright_config.slow_mo_ms,
                    user_agent=self.config.user_agent,
                ),
            )
        return cast(
            Browser | BrowserContext,
            browser_type.launch(
                headless=self.playwright_config.headless,
                slow_mo=self.playwright_config.slow_mo_ms,
            ),
        )

    def _search_artist(self, page: Page, artist: str) -> list[TracklistSearchResult]:
        try:
            page.goto("https://www.1001tracklists.com/", wait_until="domcontentloaded")
            self._detect_block(page, f"search-start-{artist}")

            # Fail fast if the search box is still not present (e.g. undetected block)
            try:
                page.locator("#sBoxSel").select_option("9", timeout=5000)
            except TimeoutError:
                self._save_debug(page, f"search-start-timeout-{artist}")
                self._detect_block(page, f"search-start-timeout-{artist}")
                # If detect_block didn't raise, the page changed or loaded late. Try again.
                page.locator("#sBoxSel").select_option("9", timeout=5000)

            page.locator("#sBoxInput").press_sequentially(artist, delay=random.randint(30, 80))
            timeout_ms = int(self.config.page_timeout_seconds * 1000)
            with (
                suppress(TimeoutError),
                page.expect_navigation(wait_until="domcontentloaded", timeout=timeout_ms),
            ):
                page.keyboard.press("Enter")
            self._detect_block(page, f"search-results-{artist}")
            content = page.content()
            if "returns nothing!" in content.lower():
                return []

            soup = BeautifulSoup(content, "lxml")
            main_content = soup.find(id="csMiddle")
            results = (
                self._tracklist_links(BeautifulSoup(str(main_content), "lxml"))
                if main_content
                else []
            )
            if not results:
                self._save_debug(page, f"empty-search-{artist}")
            return results
        except TracklistsBlockedError:
            raise
        except (TimeoutError, Error) as error:
            self._save_debug(page, f"failed-search-{artist}")
            raise TracklistsAbortedError(
                "Browser timed out or was blocked by bot detection"
            ) from error

    def _load_tracklist(self, page: Page, url: str) -> str | None:
        try:
            page.goto(url, wait_until="domcontentloaded")
            self._detect_block(page, self._safe_name(url))
            try:
                page.wait_for_selector("div.tlpItem", timeout=10_000)
            except TimeoutError:
                self._save_debug(page, f"no-tracks-{self._safe_name(url)}")
                return None
            # The page script fills play counts after the rows render; keep whatever filled.
            with suppress(TimeoutError):
                page.wait_for_function(PLAYS_FILLED_JS, timeout=5_000)
            return page.content()
        except TracklistsBlockedError:
            raise
        except (TimeoutError, Error) as error:
            self._save_debug(page, f"blocked-tracklist-{self._safe_name(url)}")
            raise TracklistsAbortedError(
                "Browser timed out or was blocked by bot detection"
            ) from error

    def _detect_block(self, page: Page, name: str) -> None:
        content, title, url = self._page_state(page)

        is_blocked = self._looks_blocked(content, title, url)
        is_usable = self._looks_usable(content)

        if not is_blocked and is_usable:
            return

        self._save_debug(page, f"blocked-{name}")
        if self.config.pause_for_captcha:
            self._wait_for_manual_captcha(page, name)
            content, title, url = self._page_state(page)
            if not self._looks_blocked(content, title, url) and self._looks_usable(content):
                return
            self._save_debug(page, f"still-blocked-{name}")
        raise TracklistsBlockedError(f"1001tracklists blocked browser page: {page.url}")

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
        content = content.lower()
        usable_terms = (
            'id="sboxinput"',
            "id='sboxinput'",
            "tlpitem",
            "/tracklist/",
        )
        return any(term in content for term in usable_terms)

    @staticmethod
    def _looks_blocked(content: str, title: str, url: str = "") -> bool:
        content = content.lower()
        title = title.lower()
        url = url.lower()
        blocked_terms = (
            "captcha",
            "turnstile",
            "error 403",
            "access denied",
            "checking your browser",
            "challenges.cloudflare.com",
            "cf-turnstile",
            "captcha=1",
            "just a moment",
            "verify you are human",
            "attention required",
            "cloudflare",
            "security check",
        )
        return any(term in content or term in title or term in url for term in blocked_terms)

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

    def _tracklist_links(self, soup: BeautifulSoup) -> list[TracklistSearchResult]:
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

    def _skip_tracklist_result(self, result: TracklistSearchResult) -> bool:
        return self._tracklist_result_skip_reason(result) is not None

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
        parsed = urlparse(url)
        scheme = parsed.scheme or "https"
        netloc = parsed.netloc or "www.1001tracklists.com"
        path = unquote(parsed.path).rstrip("/")
        return f"{scheme}://{netloc}{path}"

    def _skip_loaded_tracklist(self, html: str) -> bool:
        return self._loaded_tracklist_skip_reason(html) is not None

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
                    artist=artist,  # Original for presentation
                    title=track_title,
                    source="1001tracklists",
                    source_url=url,
                    context={
                        "tracklist_title": title,
                        "recorded_at": recorded_at,
                        "cue": cue,
                        "genres": genres,
                        "plays": OneThousandOneTracklistsExtractor._plays(item),
                    },
                    media_references=(
                        {"soundcloud": soundcloud_ref}
                        if (
                            soundcloud_ref := OneThousandOneTracklistsExtractor._soundcloud_ref(
                                item
                            )
                        )
                        else {}
                    ),
                    parser_method="1001tracklists-html",
                    parser_version="1",
                    confidence=0.95,
                )
            )
        return discoveries

    @staticmethod
    def _plays(item: Tag) -> int | None:
        """The track's play count across all 1001tracklists sets; unreleased IDs have none."""
        badge = item.select_one(PLAYS_BADGE)
        text = badge.get_text(strip=True).replace(",", "") if badge else ""
        return int(text) if text.isdigit() else None

    @staticmethod
    def _soundcloud_ref(item: Tag) -> str | None:
        """Extract a 1001Tracklists item id from a SoundCloud MediaViewer control."""
        for node in item.find_all(True):
            for value in node.attrs.values():
                values = value if isinstance(value, list) else [value]
                for attribute in values:
                    match = re.search(r"MediaViewer\s*\(([^)]*)\)", str(attribute), re.I)
                    if not match:
                        continue
                    numbers = re.findall(r"\d+", match.group(1))
                    if len(numbers) >= 3 and numbers[0] == "5" and numbers[2] == "10":
                        return str(numbers[1])
        return None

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
