"""Beatport application catalogue access and previews; no account-streaming entitlement assumed."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Literal
from urllib.parse import quote, urlsplit

import httpx
from pydantic import Field

from crate_digger.genres.models import GenreTerm
from crate_digger.integrations.beatport.auth import (
    ApplicationSession,
    BeatportError,
    read_session,
)
from crate_digger.integrations.beatport.playback import playback, preview_url
from crate_digger.models.tracklist import TrackRef
from crate_digger.plugins import LOCAL, SecretRef, secret
from crate_digger.providers.matching import complete_catalogue_match, search_queries
from crate_digger.providers.playback import PlaybackResponse, PlaybackSource
from crate_digger.providers.provider import (
    ArtworkProvider,
    BiographyProvider,
    Candidate,
    GenreProvider,
    LookupBudget,
    LookupUnavailable,
    PersonArtwork,
    PersonBiography,
    PersonCandidate,
    PersonSearch,
    Provider,
    ProviderConfig,
)
from crate_digger.text.normalise import (
    clean_token,
)
from crate_digger.text.recordings import VERSION

API = "https://api.beatport.com/v4"


class BeatportConfig(ProviderConfig):
    enabled: bool = False
    fallback_only: bool = True
    # Accepted for existing configs; independent matches now carry their own covers.
    artwork_fallback: bool = True
    auth_mode: Literal["application", "account"] = "application"
    username: SecretRef = Field(
        default_factory=lambda: secret("CRATE_DIGGER_BEATPORT_USERNAME", "beatport_username")
    )
    password: SecretRef = Field(
        default_factory=lambda: secret("CRATE_DIGGER_BEATPORT_PASSWORD", "beatport_password")
    )
    client_id: SecretRef = Field(
        default_factory=lambda: secret("CRATE_DIGGER_BEATPORT_CLIENT_ID", "beatport_client_id")
    )
    client_secret: SecretRef = Field(
        default_factory=lambda: secret(
            "CRATE_DIGGER_BEATPORT_CLIENT_SECRET", "beatport_client_secret"
        )
    )
    session_path: Path = LOCAL / "beatport-session.json"
    timeout_seconds: float = Field(default=20, gt=0, le=60)


def valid_id(value: object) -> str:
    value = str(value)
    if not value.isascii() or not value.isdigit() or int(value) <= 0:
        raise BeatportError("Beatport returned an invalid catalogue identity.")
    return value


def image_url(image: object) -> str | None:
    if not isinstance(image, dict):
        return None
    value = image.get("dynamic_uri") or image.get("uri")
    if not isinstance(value, str):
        return None
    value = value.replace("{w}", "500").replace("{h}", "500")
    try:
        parsed = urlsplit(value)
        if (
            parsed.scheme == "https"
            and parsed.hostname == "geo-media.beatport.com"
            and not parsed.username
            and not parsed.password
            and not parsed.port
            and not any(
                token in parsed.path.lower() for token in ("placeholder", "default", "no-image")
            )
        ):
            return value
    except ValueError:
        pass
    return None


def item_url(kind: str, item: dict) -> str:
    identity = valid_id(item.get("id"))
    slug = quote(str(item.get("slug") or "-"), safe="")
    return f"https://www.beatport.com/{kind}/{slug}/{identity}"


class TerritoryRestricted(BeatportError, LookupUnavailable):
    """The provider explicitly excludes this recording in the current territory."""


class IncompleteTrack(BeatportError):
    """A catalogue row has no usable recording identity."""


def artist_names(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    return [
        a["name"].strip()
        for a in value
        if isinstance(a, dict) and isinstance(a.get("name"), str) and a["name"].strip()
    ]


def candidate(item: dict) -> Candidate:
    artists = artist_names(item.get("artists"))
    remixers = artist_names(item.get("remixers"))
    title = item.get("name")
    # DJ Edits encode the original artist in the name and use a separate remixer field.
    # Only interpret that format when Beatport explicitly identifies the row as UGC.
    if item.get("is_ugc_remix") is True:
        remixers.extend(artist_names(item.get("bsrc_remixer")))
        if not artists and isinstance(title, str):
            credit, separator, name = title.partition(" - ")
            if separator and credit.strip() and name.strip():
                artists, title = [credit.strip()], name.strip()
    if not isinstance(title, str) or not title.strip() or not artists:
        raise IncompleteTrack("Beatport returned an incomplete track. Retry its lookup later.")
    title = title.strip()
    mix_name = str(item.get("mix_name") or "")
    mix_key = clean_token(mix_name)
    title_key = clean_token(title)
    # Beatport sometimes repeats a song subtitle in mix_name; append it only once.
    if (
        mix_key
        and not VERSION.search(mix_key)
        and (title_key == mix_key or title_key.endswith(" " + mix_key))
    ):
        mix_name = ""
    if title.lower().endswith(" vip"):
        title = title[:-4].rstrip() + " (VIP)"
    return Candidate(
        valid_id(item.get("id")),
        item_url("track", item),
        title,
        list(dict.fromkeys([*artists, *remixers])),
        mix_name,
        provenance={
            "catalogue_name": item["name"],
            "catalogue_mix_name": str(item.get("mix_name") or ""),
        },
        artwork_url=image_url((item.get("release") or {}).get("image")),
        # Keep only the capability in evidence. The media location is fetched on explicit play.
        playback_mode="preview" if preview_url(item.get("sample_url")) else None,
        genres=genre_terms(item),
    )


def genre_terms(item: dict) -> list[GenreTerm]:
    result = []
    for field in ("genre", "sub_genre"):
        value = item.get(field)
        if isinstance(value, dict) and isinstance(value.get("name"), str) and value["name"].strip():
            result.append(
                GenreTerm(
                    value["name"].strip(),
                    str(value.get("id", "")),
                    str((item.get("genre") or {}).get("name", "")) if field == "sub_genre" else "",
                    field == "sub_genre",
                )
            )
    return result


def results(payload: dict, kind: str) -> list[dict]:
    value = payload.get(kind, payload.get("results"))
    if isinstance(value, dict):
        value = value.get("results", value.get("data"))
    if not isinstance(value, list) or not all(isinstance(row, dict) for row in value):
        raise BeatportError("Beatport returned an unsupported catalogue response. Retry later.")
    return value


class Beatport(
    Provider[BeatportConfig],
    ArtworkProvider,
    PersonSearch,
    PlaybackSource,
    BiographyProvider,
    GenreProvider,
):
    genre_priority = 100
    name = "beatport"
    label = "Beatport"
    config_model = BeatportConfig
    config: BeatportConfig
    capabilities = ("links", "login", "artwork", "people", "playback", "genres")
    playback_mode = "preview"
    biography_fallback = True
    setup_description = "Purchase links, artist photos and labelled previews."
    check_description = (
        "Tests catalogue, artist search, biographies and preview delivery with the selected login mode. "
        "Full playback is not implemented."
    )
    login_label = "Connect Beatport previews"
    setup_fields = {
        "auth_mode": (
            "Login mode",
            "Account uses the developer portal login flow; application uses issued credentials.",
        ),
        "username": ("Beatport username", "Account mode only; stored privately."),
        "password": ("Beatport password", "Account mode only; never returned to the browser."),
        "client_id": (
            "Application client ID",
            "Application mode: issued ID. Account mode: optional override of the public docs client.",
        ),
        "client_secret": (
            "Application client secret",
            "Issued by Beatport; never returned to the browser.",
        ),
        "fallback_only": (
            "Prefer other playback sources",
            "Try other saved sources before this provider during automatic playback.",
        ),
        "queue_tracks": (
            "Tracks to match",
            "Number of current recommendations to cover in explicit matching.",
        ),
    }

    def __init__(self, config: BeatportConfig, *, transport: httpx.BaseTransport | None = None):
        super().__init__(config)
        self.transport = transport
        self.auth = ApplicationSession(config, transport)

    def health(self) -> list[str]:
        try:
            identity = self.auth.identity()
        except BeatportError as error:
            return [str(error)]
        saved = read_session(self.config.session_path)
        if saved.get("application") != identity or not saved.get("access_token"):
            return [
                "Connect Beatport previews in Settings, or run `crate-digger integrations login beatport`."
            ]
        return []

    def connection_status(self) -> dict:
        saved = read_session(self.config.session_path)
        try:
            identity = self.auth.identity()
        except BeatportError:
            identity = None
        saved = saved if identity and saved.get("application") == identity else {}
        verified = saved.get("verified", {})
        return {
            "connected": bool(saved.get("access_token")),
            "checked_at": saved.get("checked_at"),
            "features": [
                {"label": label, "status": verified.get(key, "unverified")}
                for key, label in (
                    ("catalogue", "Catalogue"),
                    ("previews", "Previews"),
                    ("artists", "Artist metadata"),
                    ("biographies", "Biographies"),
                )
            ]
            + [
                {
                    "label": "Full playback",
                    "status": "unsupported",
                    "detail": "Not implemented; application entitlement unverified.",
                },
            ],
        }

    def _get(
        self, path: str, params: dict | None = None, budget: LookupBudget | None = None
    ) -> dict:
        token = self.auth.token()
        for attempt in range(2):
            if budget is not None:
                budget.take()
            try:
                with httpx.Client(
                    transport=self.transport,
                    timeout=self.config.timeout_seconds,
                    follow_redirects=False,
                    trust_env=False,
                ) as client:
                    response = client.get(
                        API + path, params=params, headers={"Authorization": f"Bearer {token}"}
                    )
            except httpx.HTTPError:
                raise BeatportError("Beatport catalogue request failed. Retry later.") from None
            if response.status_code == 401 and attempt == 0:
                token = self.auth.token(rejected=token)
                continue
            if response.status_code != 200:
                if response.status_code == 403:
                    try:
                        restricted = (
                            response.json().get("detail", "").casefold() == "territory restricted."
                        )
                    except (ValueError, AttributeError):
                        restricted = False
                    if restricted:
                        raise TerritoryRestricted(
                            "Beatport recording is unavailable in your territory."
                        )
                message = {
                    401: "Beatport session was rejected. Reconnect the application.",
                    403: "Beatport has not granted this application access to this catalogue route.",
                    404: "Beatport could not find this catalogue resource. Recheck the saved match.",
                    429: "Beatport rate limit reached. Retry after the provider cooldown.",
                }.get(
                    response.status_code, "Beatport catalogue service is unavailable. Retry later."
                )
                raise BeatportError(message)
            try:
                payload = response.json()
                if not isinstance(payload, dict):
                    raise ValueError
                return payload
            except ValueError:
                raise BeatportError(
                    "Beatport returned invalid catalogue data. Retry later."
                ) from None
        raise BeatportError("Beatport session is unavailable. Reconnect the application.")

    def search(self, track: TrackRef) -> list[Candidate]:
        return self._search(track)

    def search_artwork(self, track: TrackRef, budget: LookupBudget) -> list[Candidate]:
        return self._search(track, budget)

    def _search(self, track: TrackRef, budget: LookupBudget | None = None) -> list[Candidate]:
        found = {}
        incomplete = False
        for query in search_queries(track.artist, track.title):
            payload = self._get(
                "/catalog/search/", {"q": query, "type": "tracks", "per_page": 10}, budget
            )
            for row in results(payload, "tracks"):
                try:
                    value = candidate(row)
                except IncompleteTrack:
                    incomplete = True
                    continue
                found.setdefault(value.external_id, value)
            if any(complete_catalogue_match(c, track.artist, track.title) for c in found.values()):
                return list(found.values())
        if incomplete and not found:
            raise IncompleteTrack("Beatport returned no usable track metadata. Retry later.")
        return list(found.values())

    def track(self, external_id: str, budget: LookupBudget | None = None) -> dict:
        identity = valid_id(external_id)
        payload = self._get(f"/catalog/tracks/{identity}/", budget=budget)
        if valid_id(payload.get("id")) != identity:
            raise BeatportError("Beatport returned a different track identity.")
        return payload

    def track_genres(self, external_id: str, budget: LookupBudget) -> list[GenreTerm]:
        return genre_terms(self.track(external_id, budget))

    def person_url(self, external_id: str) -> str | None:
        try:
            return f"https://www.beatport.com/artist/-/{valid_id(external_id)}"
        except BeatportError:
            return None

    def person_biography(self, external_id: str, budget: LookupBudget) -> PersonBiography | None:
        from bs4 import BeautifulSoup

        identity = valid_id(external_id)
        payload = self._get(f"/catalog/artists/{identity}/", budget=budget)
        if valid_id(payload.get("id")) != identity:
            raise BeatportError("Beatport returned a different artist identity.")
        raw = payload.get("bio")
        if raw is None:
            return None
        if not isinstance(raw, str):
            raise BeatportError("Beatport returned an invalid artist biography.")
        soup = BeautifulSoup(raw, "html.parser")
        for tag in soup(["script", "style"]):
            tag.decompose()
        for tag in soup.find_all("br"):
            tag.replace_with("\n\n")
        for tag in soup.find_all("p"):
            tag.insert_after("\n\n")
        text = "\n\n".join(
            " ".join(paragraph.split())
            for paragraph in soup.get_text().split("\n\n")
            if paragraph.strip()
        )
        return PersonBiography(text, self.label) if text else None

    def _people(self, query: str, limit: int, budget: LookupBudget | None = None) -> list[dict]:
        payload = self._get(
            "/catalog/search/", {"q": query, "type": "artists", "per_page": min(limit, 20)}, budget
        )
        return results(payload, "artists")[:limit]

    def search_people(self, query: str, limit: int = 10) -> list[PersonCandidate]:
        return [
            PersonCandidate(
                valid_id(row.get("id")),
                row["name"],
                item_url("artist", row),
                image_url(row.get("image")),
            )
            for row in self._people(query, limit)
            if isinstance(row.get("name"), str) and row["name"].strip()
        ]

    def _portrait(self, name: str, rows: list[dict]) -> PersonArtwork | None:
        key = clean_token(name)
        matches = {
            valid_id(row.get("id")): row
            for row in rows
            if key and isinstance(row.get("name"), str) and clean_token(row["name"]) == key
        }
        if len(matches) != 1:
            return None
        identity, row = next(iter(matches.items()))
        # Identity survives a missing photo. Namesakes without photos still cause ambiguity.
        return PersonArtwork(identity, row["name"], image_url(row.get("image")))

    def person_artwork(self, name: str, budget: LookupBudget) -> PersonArtwork | None:
        return self._portrait(name, self._people(name, 20, budget))

    def person_artwork_from_tracks(
        self, name: str, track_ids: list[str], budget: LookupBudget
    ) -> PersonArtwork | None:
        credited = []
        for identity in list(dict.fromkeys(track_ids))[:3]:
            track = self.track(identity, budget)
            credited.extend([*track.get("artists", []), *track.get("remixers", [])])
        result = self._portrait(name, credited)
        if result is None:
            # Conflicting credits are not resolved by a name-only search.
            matches = {
                str(row.get("id"))
                for row in credited
                if clean_token(row.get("name", "")) == clean_token(name)
            }
            return None if matches else self.person_artwork(name, budget)
        if result.url:
            return result
        rows = self._people(name, 20, budget)
        row = next(
            (
                row
                for row in rows
                if str(row.get("id")) == result.external_id
                and clean_token(row.get("name", "")) == clean_token(name)
            ),
            None,
        )
        return self._portrait(name, [row]) if row else result

    def playback(self, external_id: str, byte_range: str | None = None) -> PlaybackResponse:
        return playback(self, external_id, byte_range)

    def check(self) -> str:
        verified = {}
        self.auth.verified(verified)
        try:
            payload = self._get("/catalog/tracks/", {"per_page": 1})
            rows = results(payload, "tracks")
            verified["catalogue"] = "verified"
            artists = self._people("Carl Cox", 1)
            verified["artists"] = "verified"
            if artists:
                self.person_biography(valid_id(artists[0].get("id")), LookupBudget(2))
                verified["biographies"] = "verified"
            if rows:
                stream = self.playback(valid_id(rows[0].get("id")), "bytes=0-0")
                try:
                    if stream.status == 416 or not next(stream.chunks, b""):
                        raise BeatportError("Beatport returned an empty preview.")
                finally:
                    stream.close()
                verified["previews"] = "verified"
            else:
                verified["previews"] = "unverified"
        finally:
            if verified:
                self.auth.verified(verified)
        return (
            "Beatport catalogue and artist access verified. "
            + (
                "Preview delivery verified."
                if verified.get("previews") == "verified"
                else "Preview delivery remains unverified."
            )
            + " Full playback is not implemented or verified."
        )

    def login(self, notify: Callable[[str], None]) -> dict:
        self.auth.token(reconnect=True)
        message = self.check()
        return {"logged_in": True, "message": message, "connection": self.connection_status()}
