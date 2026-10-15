"""1001tracklists as a set source, through the carried-over Playwright extractor."""

from __future__ import annotations

from typing import TYPE_CHECKING

from crate_digger.app.config import AppConfig
from crate_digger.app.progress import Progress
from crate_digger.db.sets import ScrapedSet, SetTrack
from crate_digger.discovery.fetch import SearchResult

if TYPE_CHECKING:
    from crate_digger.integrations.tracklists_1001.extractor import Discovery


class TracklistsSource:
    """1001tracklists through the carried-over Playwright extractor."""

    name = "1001tracklists"

    def __init__(self, config: AppConfig, headed: bool = False):
        self.config = config.tracklists_1001.model_copy(update={"pause_for_captcha": headed})
        self.playwright = config.playwright.model_copy(
            update={"headless": config.playwright.headless and not headed}
        )

    def search(
        self, names: list[str], known_urls: set[str], progress: Progress | None = None
    ) -> SearchResult:
        from crate_digger.integrations.tracklists_1001.extractor import (
            OneThousandOneTracklistsExtractor,
        )

        extractor = OneThousandOneTracklistsExtractor(
            self.config, names, self.playwright, known_source_urls=known_urls
        )
        result = extractor.search(progress)
        return SearchResult(
            sets=_group_discoveries(result.discoveries, self.name),
            checks=result.stats.artist_checks,
            blocked=result.stats.blocked,
            reason=result.stats.abort_reason,
        )

    def fetch(self, url: str) -> ScrapedSet:
        from playwright.sync_api import sync_playwright
        from playwright_stealth import Stealth

        from crate_digger.integrations.tracklists_1001.extractor import (
            OneThousandOneTracklistsExtractor,
        )

        extractor = OneThousandOneTracklistsExtractor(self.config, [], self.playwright)
        with sync_playwright() as playwright:
            browser = extractor._launch_browser(playwright)
            try:
                page = browser.new_page()
                Stealth().apply_stealth_sync(page)
                page.set_default_timeout(int(self.config.page_timeout_seconds * 1000))
                html = extractor._load_tracklist(page, url)
            finally:
                browser.close()
        if not html:
            raise ValueError(f"No tracklist found at {url}")
        discoveries = extractor.parse_tracklist(html, url)
        sets = _group_discoveries(discoveries, self.name)
        if not sets:
            raise ValueError(f"No tracks found at {url}")
        return sets[0]


def _group_discoveries(discoveries: list[Discovery], source: str) -> list[ScrapedSet]:
    sets: dict[str, ScrapedSet] = {}
    for discovery in discoveries:
        context = discovery.context
        scraped = sets.setdefault(
            discovery.source_url,
            ScrapedSet(
                source=source,
                url=discovery.source_url,
                title=str(context.get("tracklist_title") or discovery.source_url),
                tracks=[],
                recorded_at=context.get("recorded_at"),
                genres=list(context.get("genres") or []),
            ),
        )
        scraped.tracks.append(
            SetTrack(
                discovery.artist, discovery.title, context.get("cue", ""), context.get("plays")
            )
        )
    return list(sets.values())
