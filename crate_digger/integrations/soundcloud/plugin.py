"""Source references and public SoundCloud upload search; embed HTML is never executed."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

import httpx
from pydantic import Field

from crate_digger.genres.models import GenreTerm
from crate_digger.integrations.soundcloud.account import AccountSession
from crate_digger.integrations.soundcloud.auth import ApplicationSession
from crate_digger.integrations.soundcloud.matching import artwork_url
from crate_digger.integrations.soundcloud.parsing import ParsingConfig
from crate_digger.integrations.soundcloud.playback import api_json, playback
from crate_digger.integrations.soundcloud.search import UploadSearch
from crate_digger.models.tracklist import TrackRef
from crate_digger.plugins import LOCAL, SecretRef, secret
from crate_digger.providers.matching import version_credits_match
from crate_digger.providers.playback import HLSPlaybackSource, PlaybackResponse, PlaybackUnavailable
from crate_digger.providers.provider import (
    Candidate,
    GenreProvider,
    LookupBudget,
    LookupDeferred,
    Provider,
    ProviderConfig,
    ReferenceResolver,
    TrackArtworkProvider,
)

MEDIA_ENDPOINT = "https://www.1001tracklists.com/ajax/get_medialink.php"


class SoundCloudConfig(ProviderConfig):
    parsing: ParsingConfig = Field(default_factory=ParsingConfig)
    enabled: bool = False
    fallback_only: bool = True
    timeout_seconds: float = Field(default=20, gt=0, le=60)
    client_id: SecretRef = Field(
        default_factory=lambda: secret("CRATE_DIGGER_SOUNDCLOUD_CLIENT_ID", "soundcloud_client_id")
    )
    client_secret: SecretRef = Field(
        default_factory=lambda: secret(
            "CRATE_DIGGER_SOUNDCLOUD_CLIENT_SECRET", "soundcloud_client_secret"
        )
    )
    session_path: Path = LOCAL / "soundcloud-session.json"
    auth_mode: Literal["application", "account"] = "application"
    account_token: SecretRef = Field(
        default_factory=lambda: secret(
            "CRATE_DIGGER_SOUNDCLOUD_ACCOUNT_TOKEN", "soundcloud_account_token"
        )
    )


class SoundCloud(
    Provider[SoundCloudConfig],
    ReferenceResolver,
    HLSPlaybackSource,
    TrackArtworkProvider,
    GenreProvider,
):
    name = "soundcloud"
    label = "SoundCloud"
    setup_description = "Find SoundCloud uploads and play tracks using an account session or application credentials."
    search_without_references = True
    check_description = (
        "Verifies the selected account session or application credentials with SoundCloud. "
        "Full playback availability is checked per track."
    )
    setup_fields = {
        "parsing.api_key": (
            "Upload parsing OpenAI API key",
            "Responses Structured Outputs parses new upload metadata; saved parses are reused.",
        ),
        "auth_mode": (
            "Login mode",
            "Account uses your browser session without Artist Pro (unofficial). "
            "Application uses registered API credentials.",
        ),
        "client_id": (
            "Application client ID",
            "From a registered SoundCloud application. Required for in-app playback only.",
        ),
        "client_secret": (
            "Application client secret",
            "From the same SoundCloud application. Stored privately on the server.",
        ),
        "fallback_only": (
            "Prefer other playback sources",
            "Try other saved sources before this provider during automatic playback.",
        ),
        "queue_tracks": ("Tracks to match", "Number of current recommendations to look up."),
    }
    capabilities = ("links", "references", "playback", "login", "artwork", "genres")
    login_label = "Sign in to SoundCloud"
    config_model = SoundCloudConfig
    config: SoundCloudConfig

    def __init__(self, config: SoundCloudConfig, transport=None):
        super().__init__(config)
        self.transport = transport
        self.uploads = UploadSearch(config, transport)
        self.auth = (
            AccountSession(config, transport)
            if config.auth_mode == "account"
            else ApplicationSession(config, transport)
        )

    def health(self) -> list[str]:
        parsing_hints = (
            []
            if self.config.parsing.api_key.read()
            else [
                "SoundCloud upload-name parsing needs an OpenAI API key in parsing.api_key "
                "(defaults to CRATE_DIGGER_OPENAI_API_KEY or the openai_api_key secret file)."
            ]
        )
        if isinstance(self.auth, AccountSession):
            return parsing_hints + (
                []
                if self.auth.session.status()["connected"]
                else [
                    "Choose Sign in to SoundCloud in Settings → Connections and approve the browser link. "
                    "No Artist Pro or app key is needed."
                ]
            )
        return [
            *parsing_hints,
            "SoundCloud checks source references first, then searches public uploads; run `links match --provider soundcloud` to fill missing links.",
            *(
                [
                    "Save a registered SoundCloud application's client ID and secret in Settings for in-app playback. External links need no credentials."
                ]
                if not (self.config.client_id.read() and self.config.client_secret.read())
                else []
            ),
        ]

    def check(self) -> str:
        if isinstance(self.auth, AccountSession):
            return self.auth.check()
        # An authenticated read also validates cached tokens against SoundCloud rather than
        # mistaking a reachable website or an unexpired local token for a working connection.
        result = api_json(self, "/tracks?q=music&limit=1&linked_partitioning=true")
        if not isinstance(result.get("collection"), list):
            raise PlaybackUnavailable("SoundCloud returned an invalid API connection response.")
        return "SoundCloud application API access verified. Full playback depends on each track's off-platform availability."

    def connection_status(self) -> dict:
        return self.auth.session.status() if isinstance(self.auth, AccountSession) else {}

    def login(self, notify: Callable[[str], None]) -> dict:
        if isinstance(self.auth, AccountSession):
            return self.auth.login(notify)
        return {"logged_in": True, "message": self.check()}

    def playback(self, external_id: str, byte_range: str | None = None) -> PlaybackResponse:
        return playback(self, external_id, byte_range)

    def playback_cache_identity(self) -> str:
        return self.auth.identity()

    def playback_resource(
        self, external_id: str, resource: str, byte_range: str | None = None
    ) -> PlaybackResponse:
        return playback(self, external_id, byte_range, resource)

    def track_genres(self, external_id: str, budget: LookupBudget) -> list[GenreTerm]:
        if not external_id.isascii() or not external_id.isdigit() or int(external_id) <= 0:
            raise ValueError("Invalid provider track identity")
        with httpx.Client(timeout=self.config.timeout_seconds, transport=self.transport) as client:
            if not self.uploads.client_id:
                self.uploads.discover(client, budget)
            response = self.uploads.get(
                client,
                f"https://api-v2.soundcloud.com/tracks/{external_id}",
                budget,
                params={"client_id": self.uploads.client_id},
            )
        item = response.json()
        if str(item.get("id")) != external_id:
            raise ValueError("Provider returned a different recording")
        value = item.get("genre")
        return [GenreTerm(value.strip())] if isinstance(value, str) and value.strip() else []

    def track_artwork(self, external_id: str, budget: LookupBudget | None = None) -> str | None:
        if not external_id.isascii() or not external_id.isdigit() or int(external_id) <= 0:
            raise ValueError("Invalid SoundCloud track identity")
        if budget is not None:
            budget.take()
        with httpx.Client(timeout=self.config.timeout_seconds, transport=self.transport) as client:
            response = client.get(
                "https://soundcloud.com/oembed",
                params={
                    "format": "json",
                    "url": f"https://api.soundcloud.com/tracks/{external_id}",
                },
            )
        if response.status_code in (404, 410):
            return None
        response.raise_for_status()
        meta = response.json()
        if not isinstance(meta, dict) or meta.get("provider_name") != "SoundCloud":
            raise ValueError("Malformed SoundCloud artwork response")
        return artwork_url(meta.get("thumbnail_url"))

    def resolve(
        self, track: TrackRef, references: list[dict], budget: LookupBudget | None = None
    ) -> Candidate | None:
        error = None
        try:
            found = self._resolve_references(track, references, budget)
            if found:
                return found
        except LookupDeferred:
            raise
        except Exception as failure:
            error = failure
        found = self.uploads.search(track, budget)
        if found:
            return found
        if error:
            raise error
        return None

    def _resolve_references(
        self, track: TrackRef, references: list[dict], budget: LookupBudget | None = None
    ) -> Candidate | None:
        errors = []
        seen = set()
        with httpx.Client(timeout=self.config.timeout_seconds, transport=self.transport) as client:
            for reference in references:
                if (
                    reference["source"] != "1001tracklists"
                    or not reference["reference"].isascii()
                    or not reference["reference"].isdigit()
                ):
                    continue
                reference_id = (reference["source"], reference["reference"])
                if reference_id in seen:
                    continue
                seen.add(reference_id)
                try:
                    if budget is not None:
                        budget.take()
                    response = client.get(
                        MEDIA_ENDPOINT,
                        params={
                            "idObject": "5",
                            "idItem": reference["reference"],
                            "idSource": "10",
                        },
                    )
                    response.raise_for_status()
                    payload = response.json()
                    if (
                        isinstance(payload, dict)
                        and payload.get("success") is False
                        and payload.get("noLinkFound") is True
                    ):
                        continue
                    if (
                        not isinstance(payload, dict)
                        or payload.get("success") is not True
                        or not isinstance(payload.get("data"), list)
                    ):
                        raise ValueError("Malformed or unsuccessful media response")
                    for item in payload["data"]:
                        found = self._reference_candidate(client, track, reference, item, budget)
                        if found is not None:
                            return found
                except LookupDeferred:
                    raise
                except Exception as error:
                    errors.append(error)
        if errors:
            raise RuntimeError(
                f"SoundCloud resolution failed for {len(errors)} references: {errors[0]}"
            ) from errors[0]
        return None

    def _reference_candidate(self, client, track, reference, item, budget):
        if (
            not isinstance(item, dict)
            or item.get("isDeleted") not in (False, 0, "0")
            or str(item.get("source")) != "10"
        ):
            return None
        external_id = str(item.get("playerId", ""))
        if not external_id.isascii() or not external_id.isdigit() or int(external_id) <= 0:
            return None
        # A fixed-host external page works without trusting returned iframe HTML.
        media_url = f"https://api.soundcloud.com/tracks/{external_id}"
        url = f"https://w.soundcloud.com/player/?url=https%3A%2F%2Fapi.soundcloud.com%2Ftracks%2F{external_id}"
        if budget is not None:
            budget.take()
        check = client.get(
            "https://soundcloud.com/oembed",
            params={"format": "json", "url": media_url},
        )
        if check.status_code in (404, 410):
            return None
        check.raise_for_status()
        meta = check.json()
        if (
            not isinstance(meta, dict)
            or meta.get("provider_name") != "SoundCloud"
            or not isinstance(meta.get("title"), str)
            or not meta["title"].strip()
        ):
            raise ValueError("Malformed SoundCloud identity response")
        # Use a permalink only when the service supplies a safe track URL.
        permalink = item.get("url")
        if isinstance(permalink, str):
            parsed = urlsplit(permalink)
            if (
                parsed.scheme == "https"
                and parsed.hostname in ("soundcloud.com", "www.soundcloud.com")
                and not parsed.username
                and not parsed.password
                and len(parsed.path.strip("/").split("/")) == 2
            ):
                url = permalink
        # Strip only oEmbed's attribution framing before metadata extraction.
        raw_title, _, uploader = meta["title"].rpartition(" by ")
        parsed_upload = self.uploads.parser.parse(
            {
                "title": raw_title or meta["title"],
                "publisher_artist": None,
                "uploader": uploader if raw_title else None,
                "description": "",
                "duration_ms": None,
            },
            budget,
        )
        if not parsed_upload.is_single_track or not parsed_upload.base_title:
            return None
        title = parsed_upload.title()
        if not version_credits_match(track.title, title):
            return None
        return Candidate(
            external_id,
            url,
            title,
            artwork_url=artwork_url(meta.get("thumbnail_url")),
            provenance={
                "source": reference["source"],
                "source_url": reference["source_url"],
                "reference": reference["reference"],
                "tracklist_id": str(reference["tracklist_id"]),
                "upload_title": meta["title"],
                "parser_model": self.config.parsing.model,
            },
        )
