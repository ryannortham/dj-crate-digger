from __future__ import annotations

from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from typing import Any

import httpx
from playwright.sync_api import Error, sync_playwright
from playwright_stealth import Stealth

from crate_digger.config import PlaywrightConfig, Tracklists1001Config
from crate_digger.db import Database
from crate_digger.extractors.tracklists_1001 import OneThousandOneTracklistsExtractor
from crate_digger.normalise import canonical_key

MEDIA_ENDPOINT = "https://www.1001tracklists.com/ajax/get_medialink.php"


@dataclass(frozen=True)
class SoundCloudLookupSummary:
    matched: int = 0
    missed: int = 0
    failed: int = 0
    skipped: int = 0


class SoundCloudResolver:
    """Resolve SoundCloud ids attached to 1001Tracklists entries."""

    def __init__(
        self,
        config: Tracklists1001Config,
        db: Database,
        playwright_config: PlaywrightConfig | None = None,
        fetch_json: Callable[[str], dict[str, Any]] | None = None,
    ) -> None:
        self.config = config
        self.db = db
        self.playwright_config = playwright_config or PlaywrightConfig()
        self._fetch_json = fetch_json or self._http_fetch_json

    @staticmethod
    def _http_fetch_json(source_item_id: str) -> dict[str, Any]:
        response = httpx.get(
            MEDIA_ENDPOINT,
            params={"idObject": "5", "idItem": source_item_id, "idSource": "10"},
            timeout=20,
            follow_redirects=True,
        )
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict):
            raise ValueError("1001Tracklists media response was not an object")
        return payload

    @staticmethod
    def preferred_result(payload: dict[str, Any]) -> dict[str, Any] | None:
        """Return the first valid SoundCloud record without reading returned iframe HTML."""
        data = payload.get("data")
        if payload.get("success") is not True or not isinstance(data, list):
            return None
        for result in data:
            if not isinstance(result, dict) or result.get("isDeleted") is True:
                continue
            if str(result.get("source", "")) != "10":
                continue
            track_id = str(result.get("playerId", ""))
            if not track_id.isdigit():
                continue
            account = result.get("account")
            duration = result.get("duration")
            return {
                "track_id": track_id,
                "account": account if isinstance(account, str) and account else None,
                "duration_seconds": int(str(duration)) if str(duration).isdigit() else None,
            }
        return None

    def lookup_candidates(
        self, candidate_ids: list[int], force: bool = False
    ) -> SoundCloudLookupSummary:
        rows = self.db.soundcloud.lookup_rows(candidate_ids)
        grouped: dict[int, list[Any]] = {}
        for row in rows:
            grouped.setdefault(int(row["id"]), []).append(row)

        matched = missed = failed = skipped = 0
        for candidate_id, references in grouped.items():
            if not force and not self.db.soundcloud.can_attempt(
                candidate_id, self.config.soundcloud_retry_cooldown_days
            ):
                skipped += 1
                continue
            errors = 0
            result = None
            source_url = ""
            for reference in references:
                source_url = str(reference["source_url"])
                try:
                    result = self.preferred_result(
                        self._fetch_json(str(reference["source_item_id"]))
                    )
                except Exception:
                    errors += 1
                    continue
                if result:
                    break
            if result:
                self.db.soundcloud.save_match(
                    candidate_id,
                    result["track_id"],
                    result["account"],
                    result["duration_seconds"],
                    source_url,
                )
                matched += 1
            elif errors == len(references):
                self.db.soundcloud.save_attempt(candidate_id)
                failed += 1
            else:
                self.db.soundcloud.save_attempt(candidate_id)
                missed += 1
        return SoundCloudLookupSummary(matched, missed, failed, skipped)

    def backfill(
        self, force: bool = False, recent_days: int | None = None
    ) -> SoundCloudLookupSummary:
        """Refresh media references for only the current approved, unreviewed queue."""
        rows = self.db.soundcloud.current_queue_candidates(recent_days=recent_days)
        by_page: dict[str, dict[str, int]] = {}
        for row in rows:
            targets = by_page.setdefault(str(row["source_url"]), {})
            candidate_id = int(row["id"])
            targets[str(row["canonical_key"])] = candidate_id
            _, _, evidence_key = canonical_key(row["raw_artist"], row["raw_title"])
            targets[evidence_key] = candidate_id
        page_failures = 0
        loaded_candidate_ids: set[int] = set()
        if by_page:
            extractor = OneThousandOneTracklistsExtractor(self.config, [], self.playwright_config)
            with sync_playwright() as playwright:
                browser = extractor._launch_browser(playwright)
                page = browser.new_page()
                Stealth().apply_stealth_sync(page)
                page.set_default_timeout(int(self.config.page_timeout_seconds * 1000))
                try:
                    for source_url, targets in by_page.items():
                        try:
                            html = extractor._load_tracklist(page, source_url)
                            if not html:
                                page_failures += 1
                                continue
                            loaded_candidate_ids.update(targets.values())
                            for discovery in extractor.parse_tracklist(html, source_url):
                                ref = discovery.media_references.get("soundcloud")
                                _, _, key = canonical_key(discovery.artist, discovery.title)
                                if ref and key in targets:
                                    self.db.soundcloud.save_reference(targets[key], source_url, ref)
                        except Exception:
                            page_failures += 1
                finally:
                    with suppress(Error):
                        browser.close()
        candidate_ids = {int(row["id"]) for row in rows}
        referenced_ids = {
            int(row["id"]) for row in self.db.soundcloud.lookup_rows(list(candidate_ids))
        }
        missing_references = len(loaded_candidate_ids - referenced_ids)
        resolved = self.lookup_candidates(list(candidate_ids), force=force)
        return SoundCloudLookupSummary(
            resolved.matched,
            resolved.missed + missing_references,
            resolved.failed + page_failures,
            resolved.skipped,
        )
