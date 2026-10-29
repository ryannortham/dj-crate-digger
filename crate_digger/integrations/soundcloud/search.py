"""Bounded public SoundCloud search. Account and playback credentials never leave playback."""

import json
import re
from urllib.parse import urlsplit

import httpx

from crate_digger.integrations.soundcloud.matching import upload_candidate
from crate_digger.integrations.soundcloud.parsing import UploadParser
from crate_digger.providers.matching import best_match, search_queries


class UploadSearch:
    def __init__(self, config, transport=None):
        self.config = config
        self.transport = transport
        self.parser = UploadParser(config.parsing, transport)
        # A web session may already contain a public client identifier. Search also
        # works without account/playback configuration or saved credentials.
        path = getattr(config, "session_path", None)
        try:
            saved = json.loads(path.read_text()) if path else {}
        except (OSError, ValueError):
            saved = {}
        self.client_id = (
            saved.get("client_id")
            if isinstance(saved, dict) and saved.get("mode") == "account"
            else None
        )

    def get(self, client, url, budget, **kwargs):
        if budget is not None:
            budget.take()
        response = client.get(url, **kwargs)
        response.raise_for_status()
        return response

    def discover(self, client, budget):
        """Read the same public client identifier as yt-dlp, with bounded asset requests."""
        page = self.get(client, "https://soundcloud.com/", budget).text
        scripts = re.findall(r'<script[^>]+src="([^"]+)"', page)
        for src in reversed(scripts[-4:]):
            parsed = urlsplit(src)
            if parsed.scheme != "https" or parsed.hostname != "a-v2.sndcdn.com":
                continue
            script = self.get(client, src, budget).text
            match = re.search(r'client_id\s*:\s*"([0-9a-zA-Z]{32})"', script)
            if match:
                self.client_id = match[1]
                return
        raise ValueError("SoundCloud public search is unavailable; retry later")

    def search(self, track, budget=None):
        candidates = {}
        with httpx.Client(timeout=self.config.timeout_seconds, transport=self.transport) as client:
            if not self.client_id:
                self.discover(client, budget)
            # Two distinct queries bound recall work per recording; never follow pagination.
            for query in search_queries(track.artist, track.title)[:2]:
                for attempt in range(2):
                    if budget is not None:
                        budget.take()
                    response = client.get(
                        "https://api-v2.soundcloud.com/search/tracks",
                        params={"q": query, "limit": 10, "client_id": self.client_id},
                    )
                    if response.status_code in (401, 403) and attempt == 0:
                        self.discover(client, budget)
                        continue
                    response.raise_for_status()
                    break
                payload = response.json()
                if not isinstance(payload, dict) or not isinstance(payload.get("collection"), list):
                    raise ValueError("Malformed SoundCloud search response")
                for item in payload["collection"]:
                    if not isinstance(item, dict):
                        raise ValueError("Malformed SoundCloud search candidate")
                    if str(item.get("id", "")) in candidates:
                        continue
                    candidate = upload_candidate(item, self.parser, budget)
                    if candidate:
                        candidate.provenance["query"] = query
                        candidates[candidate.external_id] = candidate
                        exact = best_match([candidate], track.artist, track.title)
                        if exact and exact[1] == 100:
                            return candidate
                result = best_match(list(candidates.values()), track.artist, track.title)
                if result and result[1] >= self.config.match_threshold:
                    return result[0]
        return None
