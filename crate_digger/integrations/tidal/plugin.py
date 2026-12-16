"""Tidal as a track provider for listening."""

from __future__ import annotations

import hashlib
import json
import re
import warnings
from collections.abc import Callable
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import RLock, local
from time import monotonic
from typing import Any

from crate_digger.app import login_control
from crate_digger.genres.models import GenreTerm
from crate_digger.models.tracklist import TrackRef
from crate_digger.plugins import LOCAL
from crate_digger.providers.matching import complete_catalogue_match, search_queries
from crate_digger.providers.playback import FilePlaybackSource, PlaybackUnavailable, PreparedFile
from crate_digger.providers.provider import (
    ArtworkProvider,
    BiographyProvider,
    Candidate,
    DownloadSessionProvider,
    GenreProvider,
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
)
from crate_digger.text.recordings import VERSION

warnings.filterwarnings("ignore", category=DeprecationWarning, module="tidalapi.*")
_AUTH_LOCK = RLock()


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


class Tidal(
    Provider[TidalConfig],
    ArtworkProvider,
    FilePlaybackSource,
    PersonSearch,
    BiographyProvider,
    GenreProvider,
    DownloadSessionProvider,
):
    name = "tidal"
    label = "Tidal"
    setup_description = "Match tracks for listening."
    check_description = "Checks your saved sign-in with Tidal."
    capabilities = ("links", "login", "artwork", "playback", "people", "genres")
    login_browser = True
    config_model = TidalConfig
    moved_keys = {"tidal": "providers.tidal"}
    config: TidalConfig
    lookup_workers = 4

    def __init__(self, config: TidalConfig, transport=None):
        super().__init__(config)
        self.transport = transport
        self._sessions = local()
        self._session_lock = _AUTH_LOCK

    def health(self) -> list[str]:
        try:
            saved = json.loads(self.config.session_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            saved = None
        # A saved refresh token renews the session; a revoked one fails on first use instead.
        if isinstance(saved, dict) and (saved.get("refresh_token") or {}).get("data"):
            return []
        return ["Run `crate-digger integrations login tidal` to link tracks."]

    def connection_status(self) -> dict:
        """Expose saved-session state without making account requests."""
        return {"connected": not self.health()}

    def check(self) -> str:
        if not self.session().check_login():
            raise RuntimeError("Tidal could not verify your account. Sign in again and retry.")
        return "Your Tidal account is connected."

    def login(self, notify: Callable[[str], None]) -> dict:
        """Device-code login that works headless: notify() receives the link to open."""
        import tidalapi

        session = tidalapi.Session()
        login_control.checkpoint()
        link = session.get_link_login()
        notify(
            f"Open https://{link.verification_uri_complete} to log in to Tidal "
            f"(code {link.user_code}, expires in {int(link.expires_in)} s)"
        )
        deadline = monotonic() + link.expires_in
        interval = max(1, link.interval)
        while monotonic() < deadline:
            login_control.checkpoint()
            response = session.request_session.post(
                session.config.api_oauth2_token,
                {
                    "client_id": session.config.client_id,
                    "client_secret": session.config.client_secret,
                    "device_code": link.device_code,
                    "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                    "scope": "r_usr w_usr w_sub",
                },
                timeout=20,
            )
            login_control.checkpoint()
            payload = response.json()
            if response.ok:
                if session.process_auth_token(payload, is_pkce_token=False):
                    break
                return {"logged_in": False}
            error = payload.get("error")
            if error == "slow_down":
                interval = min(interval + 5, 30)
            elif error == "expired_token":
                raise TimeoutError("Tidal sign-in expired. Start again.")
            elif error != "authorization_pending":
                raise RuntimeError("Tidal sign-in was declined or is unavailable. Start again.")
            login_control.wait(interval)
        else:
            raise TimeoutError("Tidal sign-in expired. Start again.")
        login_control.checkpoint()
        logged_in = bool(session.check_login())
        if not logged_in:
            return {"logged_in": False}
        self.config.session_path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=self.config.session_path.parent, delete=False) as file:
            temporary = Path(file.name)
        try:
            with self._session_lock, login_control.commit():
                session.save_session_to_file(temporary)
                temporary.chmod(0o600)
                temporary.replace(self.config.session_path)
        finally:
            temporary.unlink(missing_ok=True)
        return {"logged_in": logged_in}

    def session(self, budget: LookupBudget | None = None) -> Any:
        if getattr(self._sessions, "session", None) is None:
            import tidalapi

            # Each worker owns its HTTP session. Serialise sign-in/refresh during setup.
            with self._session_lock:
                try:
                    saved = json.loads(self.config.session_path.read_text(encoding="utf-8"))
                    previous_token = (saved.get("access_token") or {}).get("data")
                except (OSError, ValueError):
                    previous_token = None
                session = tidalapi.Session()
                from crate_digger.integrations.tidal.genres import budgeted_auth

                with budgeted_auth(session, budget):
                    loaded = self.config.session_path.exists() and session.load_session_from_file(
                        self.config.session_path
                    )
                if not loaded:
                    raise RuntimeError(
                        "Tidal session missing or expired; run crate-digger integrations login tidal"
                    )
                if previous_token and session.access_token != previous_token:
                    from crate_digger.app.connections import _atomic_write

                    _atomic_write(
                        self.config.session_path,
                        json.dumps(
                            {
                                key: {"data": getattr(session, key)}
                                for key in (
                                    "token_type",
                                    "session_id",
                                    "access_token",
                                    "refresh_token",
                                    "is_pkce",
                                )
                            }
                        ),
                    )
                self._sessions.session = session
        return self._sessions.session

    def download_session(self) -> dict[str, str]:
        session = self.session()
        if not session.access_token or not session.user.id:
            raise RuntimeError("Reconnect Tidal in Connections, then retry the download.")
        return {"access_token": session.access_token, "user_id": str(session.user.id)}

    def search(self, track: TrackRef) -> list[Candidate]:
        return self._search(track)

    def track_genres(self, external_id: str, budget: LookupBudget) -> list[GenreTerm]:
        from crate_digger.integrations.tidal.genres import track_genres

        return track_genres(self, external_id, budget)

    def playback_cache_identity(self) -> str | None:
        try:
            return hashlib.sha256(self.config.session_path.read_bytes()).hexdigest()
        except OSError:
            return None

    def prepare_file(self, external_id: str) -> PreparedFile:
        from crate_digger.integrations.tidal.playback import prepare_file

        try:
            session = self.session()
        except Exception:
            raise PlaybackUnavailable(
                "Tidal login is unavailable. Reconnect Tidal in integrations login."
            ) from None
        return prepare_file(session, external_id)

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
            if any(complete_catalogue_match(c, track.artist, track.title) for c in seen.values()):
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
