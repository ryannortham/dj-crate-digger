"""1001tracklists as a tracklist source, through the carried-over Playwright extractor."""

from __future__ import annotations

from collections.abc import Sequence
from contextlib import ExitStack, contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pydantic import Field

from crate_digger.app.progress import Progress
from crate_digger.discovery.source import SearchResult, Signal, TracklistSource
from crate_digger.integrations.browser import BrowserConfig
from crate_digger.integrations.tracklists_1001.urls import canonical_url
from crate_digger.models.tracklist import Tracklist, TracklistEntry, TrackRef
from crate_digger.plugins import LOCAL, PluginConfig
from crate_digger.text.set_titles import djs_from_title, event_from_title, first_date

if TYPE_CHECKING:
    from crate_digger.integrations.tracklists_1001.extractor import Discovery

NAME = "1001tracklists"


class Tracklists1001Config(PluginConfig):
    max_tracklists_per_search: int = Field(default=2, ge=1)
    max_tracks_per_tracklist: int | None = None
    max_tracklist_age_days: int = Field(default=92, ge=0)
    skip_undated_tracklists: bool = False
    skip_known_tracklists: bool = True
    delay_between_artists_seconds: float = 3.0
    delay_between_tracklists_seconds: float = 3.0
    page_timeout_seconds: float = 45.0
    challenge_wait_timeout_seconds: float = Field(default=20.0, ge=0, le=60)
    # Manual CAPTCHA solving in a headed browser; set by --headed, never by the API.
    pause_for_captcha: bool = False
    captcha_wait_timeout_seconds: float = 300.0
    user_data_dir: Path | None = LOCAL / "browser" / "1001tracklists"
    save_debug_artifacts: bool = True
    debug_dir: Path = LOCAL / "debug" / "1001tracklists"
    browser: BrowserConfig = Field(default_factory=BrowserConfig)


class Tracklists1001(TracklistSource):
    canonical_url = staticmethod(canonical_url)
    name = NAME
    label = "1001tracklists"
    setup_description = "Find tracks played in DJ sets and radio shows."
    check_description = "Opens 1001tracklists with your saved browser session to check access."
    setup_fields = {
        "max_tracklists_per_search": (
            "Sets per search",
            "Maximum sets to fetch for each person searched.",
        ),
        "max_tracklist_age_days": ("Oldest set in days", "Only discover sets within this age."),
        "user_data_dir": (
            "Browser profile folder",
            "Saved browser session on the server. For a challenge, run crate-digger sync --headed at the server.",
        ),
    }
    capabilities = ("people", "url")
    config_model = Tracklists1001Config
    url_patterns = (r"https?://(www\.)?1001tracklists\.com/",)
    verification_url = "https://www.1001tracklists.com/info/unblock_ip.html"
    signals = (
        Signal(
            source=NAME,
            name="plays",
            feature="popularity_1001tracklists",
            fact_label="1001tracklists plays",
            card_label="Plays across all 1001tracklists sets",
        ),
    )
    moved_keys = {
        "tracklists_1001": "sources.1001tracklists; max_search_targets and the search target "
        "cooldowns moved to fetch",
        "playwright": "sources.1001tracklists.browser",
    }
    config: Tracklists1001Config

    def __init__(
        self, config: Tracklists1001Config, headed: bool = False, duos: Sequence[str] = ()
    ):
        browser = config.browser.model_copy(
            update={"headless": config.browser.headless and not headed}
        )
        update = {"pause_for_captcha": headed, "browser": browser}
        super().__init__(config.model_copy(update=update), headed, duos)
        self._preparing = None
        self._prepare_stack = None

    @contextmanager
    def prepare_session(self):
        from crate_digger.integrations.tracklists_1001.extractor import (
            OneThousandOneTracklistsExtractor,
        )

        extractor = OneThousandOneTracklistsExtractor(self.config, [])
        # Opening remains lazy: a pass satisfied entirely by cache needs no browser.
        with ExitStack() as stack:
            self._preparing = extractor
            self._prepare_stack = stack
            try:
                yield
            finally:
                self._preparing = None
                self._prepare_stack = None

    def health(self) -> list[str]:
        profile = self.config.user_data_dir
        if profile and profile.is_dir() and any(profile.iterdir()):
            return []
        return [
            "Run `crate-digger tracklists fetch` to create the saved browser session. "
            "Headless imports wait briefly for automatic verification; if it remains blocked, "
            "the CLI also supports --headed for manual verification."
        ]

    def check(self) -> str:
        from crate_digger.integrations.tracklists_1001.extractor import (
            OneThousandOneTracklistsExtractor,
        )

        config = self.config.model_copy(
            update={
                "pause_for_captcha": False,
                "browser": self.config.browser.model_copy(update={"headless": True}),
                "page_timeout_seconds": min(self.config.page_timeout_seconds, 15.0),
            }
        )
        OneThousandOneTracklistsExtractor(config, []).check_connection()
        return "1001tracklists opened successfully with your browser session."

    def search(
        self,
        people: list[str],
        known_urls: set[str],
        stop_after: int,
        progress: Progress | None = None,
    ) -> SearchResult:
        return self._search(people, known_urls, stop_after, progress)

    def prepare(
        self,
        person: str,
        known_urls: set[str],
        cached: dict[str, Tracklist],
        progress: Progress | None = None,
    ) -> SearchResult:
        return self._search([person], known_urls, 1, progress, cached)

    def _search(self, people, known_urls, stop_after, progress=None, cached=None) -> SearchResult:
        from crate_digger.integrations.tracklists_1001.extractor import (
            Discovery,
            OneThousandOneTracklistsExtractor,
        )

        checked_sets: dict[str, list[dict]] = {}

        def labelled(event: str, payload: dict[str, Any]) -> None:
            if event == "set_loaded":
                checked_sets.setdefault(str(payload["artist"]), []).append(
                    {"url": self.canonical_url(str(payload["url"])), "title": str(payload["title"])}
                )
            if progress:
                progress(event, {"label": self.label} | payload)

        kwargs: dict[str, Any] = {}
        if cached is not None:
            kwargs["cached_discoveries"] = {
                self.canonical_url(url): [
                    Discovery(
                        artist=entry.track.artist,
                        title=entry.track.title,
                        source_url=tracklist.url,
                        context={
                            "tracklist_title": tracklist.title,
                            "recorded_at": tracklist.recorded_at,
                            "genres": tracklist.genres,
                            "cue": entry.cue,
                            "plays": entry.signals.get("plays"),
                            **(
                                {"soundcloud_ref": entry.media_references["soundcloud"]}
                                if "soundcloud" in entry.media_references
                                else {}
                            ),
                        },
                    )
                    for entry in tracklist.entries
                ]
                for url, tracklist in cached.items()
            }
        extractor = self._preparing
        if extractor is None:
            extractor = OneThousandOneTracklistsExtractor(
                self.config, people, known_source_urls=known_urls, stop_after=stop_after, **kwargs
            )
        else:
            if extractor._page is None:
                if self._prepare_stack is None:
                    raise RuntimeError("Prepared browser session has no resource stack")
                self._prepare_stack.enter_context(extractor.browser_session())
            extractor.artists = people
            extractor.stop_after = stop_after
            extractor.known_source_urls = {
                extractor._normalise_tracklist_url(url) for url in known_urls
            }
            extractor.cached_discoveries = kwargs.get("cached_discoveries", {})
        result = extractor.search(labelled)
        return SearchResult(
            tracklists=self._tracklists(result.discoveries),
            checks=[
                check | {"sets": checked_sets.get(str(check["artist"]), [])}
                for check in result.stats.artist_checks
            ],
            blocked=result.stats.blocked,
            reason=result.stats.abort_reason,
        )

    def fetch(self, url: str) -> Tracklist:
        from crate_digger.integrations.tracklists_1001.extractor import (
            OneThousandOneTracklistsExtractor,
        )

        extractor = OneThousandOneTracklistsExtractor(self.config, [])
        html = extractor.load(url)
        if not html:
            raise ValueError(f"No tracklist found at {url}")
        tracklists = self._tracklists(extractor.parse_tracklist(html, url))
        if not tracklists:
            raise ValueError(f"No tracks found at {url}")
        return tracklists[0]

    def _tracklists(self, discoveries: list[Discovery]) -> list[Tracklist]:
        """Group track lines by set page; titles read 'DJ @ Venue, Event 2026-04-09'."""
        tracklists: dict[str, Tracklist] = {}
        for discovery in discoveries:
            context = discovery.context
            url = discovery.source_url
            if url not in tracklists:
                title = str(context.get("tracklist_title") or url)
                tracklists[url] = Tracklist(
                    source=self.name,
                    url=url,
                    title=title,
                    entries=[],
                    curators=djs_from_title(title, self.duos),
                    event=event_from_title(title),
                    recorded_at=first_date(context.get("recorded_at"), title),
                    genres=list(context.get("genres") or []),
                )
            entries = tracklists[url].entries
            entries.append(
                TracklistEntry(
                    position=len(entries) + 1,
                    track=TrackRef(discovery.artist, discovery.title),
                    cue=context.get("cue", ""),
                    signals={"plays": context.get("plays")},
                    media_references={"soundcloud": context["soundcloud_ref"]}
                    if context.get("soundcloud_ref")
                    else {},
                )
            )
        return list(tracklists.values())
