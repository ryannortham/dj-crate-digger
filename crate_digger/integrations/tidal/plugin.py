"""Tidal as a track provider for listening."""

from __future__ import annotations

import json
import re
import warnings
from collections.abc import Callable
from pathlib import Path
from threading import Lock, local
from typing import Any

from crate_digger.models.tracklist import TrackRef
from crate_digger.plugins import LOCAL
from crate_digger.providers.matching import best_match, search_queries
from crate_digger.providers.playback import PlaybackResponse, PlaybackSource, PlaybackUnavailable
from crate_digger.providers.provider import (
    ArtworkProvider,
    BiographyProvider,
    Candidate,
    LookupBudget,
    PersonArtwork,
    PersonBiography,
    PersonCandidate,
    PersonSearch,
    Provider,
    ProviderConfig,
)
from crate_digger.text.normalise import (
    clean_token,
    extract_title_credits,
    normalise_artist,
    safe_split_artists,
)
from crate_digger.text.recordings import VERSION

warnings.filterwarnings("ignore", category=DeprecationWarning, module="tidalapi.*")


class TidalConfig(ProviderConfig):
    session_path: Path = LOCAL / "tidal-session.json"


def track_artist_names(track: object) -> list[str]:
    names = [getattr(artist, "name", "") for artist in getattr(track, "artists", None) or []]
    names = [name for name in names if name]
    if names:
        return names
    primary = getattr(track, "artist", None)
    name = getattr(primary, "name", "") if primary else ""
    return [name] if name else []


def track_url(track: Any) -> str:
    for attribute in ("share_url", "url", "tidal_url"):
        value = getattr(track, attribute, None)
        if value:
            return str(value)
    return f"https://tidal.com/browse/track/{track.id}"


def track_candidate(track: Any) -> Candidate:
    title = (getattr(track, "name", "") or "").strip()
    version = getattr(track, "version", "") or ""
    version_key, title_key = clean_token(version), clean_token(title)
    # Some catalogue rows repeat a subtitle as the version; retain real mix labels.
    if (
        version_key
        and not VERSION.search(version_key)
        and (title_key == version_key or title_key.endswith(" " + version_key))
    ):
        version = ""
    if title.lower().endswith(" vip"):
        title = title[:-4].rstrip() + " (VIP)"
    return Candidate(
        external_id=str(track.id),
        url=track_url(track),
        title=title,
        artists=track_artist_names(track),
        version=version,
        provenance={
            "catalogue_name": getattr(track, "name", "") or "",
            "catalogue_version": getattr(track, "version", "") or "",
        },
        artwork_url=artwork_url(getattr(track, "album", None)),
        embed_url=f"https://embed.tidal.com/tracks/{track.id}" if str(track.id).isdigit() else None,
    )


def artwork_url(item: Any) -> str | None:
    from urllib.parse import urlsplit

    from tidalapi.album import DEFAULT_ALBUM_IMG
    from tidalapi.artist import DEFAULT_ARTIST_IMG

    image_id = (getattr(item, "cover", None) or getattr(item, "picture", None)) if item else None
    if not image_id or image_id in (DEFAULT_ALBUM_IMG, DEFAULT_ARTIST_IMG):
        return None
    value = item.image(320)
    parsed = urlsplit(value)
    if (
        parsed.scheme == "https"
        and parsed.hostname == "resources.tidal.com"
        and not parsed.username
        and not parsed.password
        and not parsed.port
    ):
        return value
    return None


class Tidal(Provider, ArtworkProvider, PlaybackSource, PersonSearch, BiographyProvider):
    name = "tidal"
    label = "Tidal"
    setup_description = "Match tracks for listening."
    check_description = "Checks your saved sign-in with Tidal."
    setup_fields = {
        "queue_tracks": (
            "Tracks to match",
            "Number of current recommendations to match for listening.",
        ),
    }
    capabilities = ("links", "login", "artwork", "playback", "people")
    config_model = TidalConfig
    moved_keys = {"tidal": "providers.tidal"}
    config: TidalConfig
    lookup_workers = 4

    def __init__(self, config: TidalConfig):
        super().__init__(config)
        self._sessions = local()
        self._session_lock = Lock()

    def health(self) -> list[str]:
        try:
            saved = json.loads(self.config.session_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            saved = None
        # A saved refresh token renews the session; a revoked one fails on first use instead.
        if isinstance(saved, dict) and (saved.get("refresh_token") or {}).get("data"):
            return []
        return ["Run `crate-digger integrations login tidal` to link tracks."]

    def check(self) -> str:
        if not self.session().check_login():
            raise RuntimeError("Tidal could not verify your account. Sign in again and retry.")
        return "Your Tidal account is connected."

    def login(self, notify: Callable[[str], None]) -> dict:
        """Device-code login that works headless: notify() receives the link to open."""
        import tidalapi

        session = tidalapi.Session()
        link, future = session.login_oauth()
        notify(
            f"Open https://{link.verification_uri_complete} to log in to Tidal "
            f"(code {link.user_code}, expires in {int(link.expires_in)} s)"
        )
        future.result(timeout=link.expires_in + 30)
        self.config.session_path.parent.mkdir(parents=True, exist_ok=True)
        session.save_session_to_file(self.config.session_path)
        self.config.session_path.chmod(0o600)
        return {"logged_in": bool(session.check_login())}

    def session(self) -> Any:
        if getattr(self._sessions, "session", None) is None:
            import tidalapi

            # Each worker owns its HTTP session. Serialise sign-in/refresh during setup.
            with self._session_lock:
                session = tidalapi.Session()
                if not self.config.session_path.exists() or not session.load_session_from_file(
                    self.config.session_path
                ):
                    raise RuntimeError(
                        "Tidal session missing or expired; run crate-digger integrations login tidal"
                    )
                self._sessions.session = session
        return self._sessions.session

    def search(self, track: TrackRef) -> list[Candidate]:
        return self._search(track)

    def playback(self, external_id: str, byte_range: str | None = None) -> PlaybackResponse:
        from crate_digger.integrations.tidal.playback import playback

        try:
            session = self.session()
        except Exception:
            raise PlaybackUnavailable(
                "Tidal login is unavailable. Reconnect Tidal in integrations login."
            ) from None
        return playback(session, external_id, byte_range)

    def search_artwork(self, track: TrackRef, budget: LookupBudget) -> list[Candidate]:
        return self._search(track, budget)

    def _search(self, track: TrackRef, budget: LookupBudget | None = None) -> list[Candidate]:
        import tidalapi

        session = self.session()
        seen: dict[str, Candidate] = {}
        for query in search_queries(track.artist, track.title):
            if budget:
                budget.take()
            results = session.search(query, models=[tidalapi.media.Track], limit=10)
            for found in results.get("tracks", []) if isinstance(results, dict) else []:
                value = track_candidate(found)
                seen.setdefault(value.external_id, value)
            for matched in seen.values():
                match = best_match([matched], track.artist, track.title)
                if not match or match[1] != 100:
                    continue
                remixers = {
                    normalise_artist(name)
                    for credit, _ in extract_title_credits(f"{matched.title} - {matched.version}")
                    for name in safe_split_artists(credit)
                }
                originals = {
                    normalise_artist(name)
                    for credit in matched.artists
                    for name in safe_split_artists(credit)
                    if normalise_artist(name) not in remixers
                }
                # A caller preserving duos must still see later, complete collaborations.
                if {normalise_artist(n) for n in safe_split_artists(track.artist)} <= originals:
                    return list(seen.values())
        return list(seen.values())

    def person_url(self, external_id: str) -> str | None:
        return f"https://tidal.com/browse/artist/{external_id}" if external_id.isdigit() else None

    def search_people(self, query: str, limit: int = 10) -> list[PersonCandidate]:
        import tidalapi

        results = self.session().search(query, models=[tidalapi.artist.Artist], limit=limit)
        artists = results.get("artists", []) if isinstance(results, dict) else []
        found = {}
        for artist in artists:
            external_id = str(getattr(artist, "id", ""))
            url = self.person_url(external_id)
            name = str(getattr(artist, "name", "") or "").strip()
            if url and name:
                found[external_id] = PersonCandidate(external_id, name, url, artwork_url(artist))
        return list(found.values())[:limit]

    def person_artwork(self, name: str, budget: LookupBudget) -> PersonArtwork | None:
        import tidalapi

        budget.take()
        results = self.session().search(name, models=[tidalapi.artist.Artist], limit=10)
        artists = results.get("artists", []) if isinstance(results, dict) else []
        # Resolve identity before considering photos: an imageless namesake still
        # makes a name-only search ambiguous. Never substitute one member of a duo.
        target = clean_token(name)
        matches = {
            str(artist.id): artist
            for artist in artists
            if target
            and clean_token(getattr(artist, "name", "")) == target
            and getattr(artist, "id", None) is not None
        }
        if len(matches) != 1:
            return None
        artist = next(iter(matches.values()))
        url = artwork_url(artist)
        return PersonArtwork(str(artist.id), artist.name, url) if url else None

    def person_artwork_from_tracks(
        self, name: str, track_ids: list[str], budget: LookupBudget
    ) -> PersonArtwork | None:
        target = clean_token(name)
        matches = {}
        for track_id in dict.fromkeys(track_ids[:3]):
            budget.take()
            track = self.session().track(track_id)
            for artist in getattr(track, "artists", None) or []:
                if target and clean_token(getattr(artist, "name", "")) == target:
                    matches[str(artist.id)] = artist
        if len(matches) > 1:
            return None
        if not matches:
            return self.person_artwork(name, budget)
        artist = next(iter(matches.values()))
        external_id = str(artist.id)
        if not (url := artwork_url(artist)):
            budget.take()
            artist = self.session().artist(artist.id)
            if str(artist.id) != external_id or clean_token(artist.name) != target:
                return None
            url = artwork_url(artist)
        if not url:
            # Search can carry a photo that the artist endpoint omits. Keep the
            # track's verified identity; a same-name result is not sufficient.
            budget.take()
            for candidate in self.search_people(name, 20):
                if candidate.external_id == external_id and clean_token(candidate.name) == target:
                    url = candidate.artwork_url
                    break
        return PersonArtwork(str(artist.id), artist.name, url) if url else None

    def person_biography(self, external_id: str, budget: LookupBudget) -> PersonBiography | None:
        from bs4 import BeautifulSoup
        from tidalapi.exceptions import ObjectNotFound

        if not external_id.isdigit():
            raise ValueError("Invalid Tidal artist ID")
        budget.take()
        try:
            payload = self.session().request.request("GET", f"artists/{external_id}/bio").json()
        except ObjectNotFound:
            return None
        raw = payload.get("text") or ""
        if not isinstance(raw, str):
            raise ValueError("Invalid Tidal biography")
        # Catalogue markup is content, never HTML to execute in the browser.
        soup = BeautifulSoup(re.sub(r"\[/?wimpLink\b[^\]]*\]", "", raw), "html.parser")
        for tag in soup(["script", "style"]):
            tag.decompose()
        for tag in soup.find_all("br"):
            tag.replace_with("\n\n")
        text = "\n\n".join(
            " ".join(paragraph.split())
            for paragraph in soup.get_text().split("\n\n")
            if paragraph.strip()
        )
        return PersonBiography(text, str(payload.get("source") or "")) if text else None
