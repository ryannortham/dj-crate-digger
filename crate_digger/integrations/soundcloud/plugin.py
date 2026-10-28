"""Source-backed SoundCloud links. Returned embed HTML is never read or executed."""

from __future__ import annotations

from urllib.parse import urlsplit

import httpx

from crate_digger.models.tracklist import TrackRef
from crate_digger.providers.provider import (
    Candidate,
    LookupBudget,
    LookupDeferred,
    Provider,
    ProviderConfig,
    ReferenceResolver,
)

MEDIA_ENDPOINT = "https://www.1001tracklists.com/ajax/get_medialink.php"


class SoundCloudConfig(ProviderConfig):
    enabled: bool = False
    fallback_only: bool = True
    timeout_seconds: float = 20


class SoundCloud(Provider, ReferenceResolver):
    name = "soundcloud"
    label = "SoundCloud"
    setup_description = "Find listening links from references in fetched tracklists."
    check_description = "Checks that SoundCloud is reachable. No account is needed."
    setup_fields = {
        "fallback_only": (
            "Prefer other playback sources",
            "Try other saved sources before this provider during automatic playback.",
        ),
        "queue_tracks": ("Tracks to match", "Number of current recommendations to look up."),
    }
    capabilities = ("links", "references")
    config_model = SoundCloudConfig
    config: SoundCloudConfig

    def __init__(self, config: SoundCloudConfig, transport=None):
        super().__init__(config)
        self.transport = transport

    def health(self) -> list[str]:
        return [
            "SoundCloud uses media references from stored tracklists; run `links backfill --provider soundcloud` for queue tracks missing references."
        ]

    def check(self) -> str:
        with httpx.Client(timeout=15.0, transport=self.transport, follow_redirects=True) as client:
            client.get("https://soundcloud.com/").raise_for_status()
        return "SoundCloud is reachable. Individual track links are checked when matching."

    def resolve(
        self, track: TrackRef, references: list[dict], budget: LookupBudget | None = None
    ) -> Candidate | None:
        errors = []
        with httpx.Client(timeout=self.config.timeout_seconds, transport=self.transport) as client:
            for reference in references:
                if (
                    reference["source"] != "1001tracklists"
                    or not reference["reference"].isascii()
                    or not reference["reference"].isdigit()
                ):
                    continue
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
                        not isinstance(payload, dict)
                        or payload.get("success") is not True
                        or not isinstance(payload.get("data"), list)
                    ):
                        raise ValueError("Malformed or unsuccessful media response")
                    for item in payload["data"]:
                        if (
                            not isinstance(item, dict)
                            or item.get("isDeleted") not in (False, 0, "0")
                            or str(item.get("source")) != "10"
                        ):
                            continue
                        external_id = str(item.get("playerId", ""))
                        if (
                            not external_id.isascii()
                            or not external_id.isdigit()
                            or int(external_id) <= 0
                        ):
                            continue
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
                            continue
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
                        return Candidate(
                            external_id,
                            url,
                            meta["title"],
                            provenance={
                                "source": reference["source"],
                                "source_url": reference["source_url"],
                                "reference": reference["reference"],
                                "tracklist_id": str(reference["tracklist_id"]),
                            },
                        )
                except LookupDeferred:
                    raise
                except Exception as error:
                    errors.append(error)
        if errors:
            raise RuntimeError(
                f"SoundCloud resolution failed for {len(errors)} references: {errors[0]}"
            ) from errors[0]
        return None
