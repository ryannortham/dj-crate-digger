"""Tidal as a track provider with the review playlist."""

from __future__ import annotations

import json
import warnings
from collections.abc import Callable
from pathlib import Path
from typing import Any

from crate_digger.models.tracklist import TrackRef
from crate_digger.plugins import LOCAL
from crate_digger.providers.matching import search_queries
from crate_digger.providers.playback import PlaybackResponse, PlaybackSource, PlaybackUnavailable
from crate_digger.providers.provider import (
    ArtworkProvider,
    Candidate,
    LookupBudget,
    PersonArtwork,
    PersonCandidate,
    PersonSearch,
    PlaylistTarget,
    Provider,
    ProviderConfig,
)
from crate_digger.text.normalise import clean_token

warnings.filterwarnings("ignore", category=DeprecationWarning, module="tidalapi.*")


class TidalConfig(ProviderConfig):
    playlist_name: str = "Crate Digger Review"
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


class Tidal(Provider, PlaylistTarget, ArtworkProvider, PlaybackSource, PersonSearch):
    name = "tidal"
    label = "Tidal"
    setup_description = "Match tracks for listening and keep a review playlist."
    check_description = "Checks your saved sign-in with Tidal. Your playlists stay unchanged."
    setup_fields = {
        "playlist_name": (
            "Review playlist name",
            "Used next time you choose Update review playlist.",
        ),
        "queue_tracks": (
            "Tracks to match",
            "Number of current recommendations to match or add to the review playlist.",
        ),
    }
    capabilities = ("links", "playlist", "login", "artwork", "playback", "people")
    config_model = TidalConfig
    moved_keys = {"tidal": "providers.tidal, with playlist_max_tracks renamed to queue_tracks"}
    config: TidalConfig

    def __init__(self, config: TidalConfig):
        super().__init__(config)
        self._session: Any = None

    @property
    def playlist_name(self) -> str:
        return self.config.playlist_name

    def health(self) -> list[str]:
        try:
            saved = json.loads(self.config.session_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            saved = None
        # A saved refresh token renews the session; a revoked one fails on first use instead.
        if isinstance(saved, dict) and (saved.get("refresh_token") or {}).get("data"):
            return []
        return ["Run `crate-digger integrations login tidal` to link tracks and sync the playlist."]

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
        if self._session is None:
            import tidalapi

            session = tidalapi.Session()
            if not self.config.session_path.exists() or not session.load_session_from_file(
                self.config.session_path
            ):
                raise RuntimeError(
                    "Tidal session missing or expired; run crate-digger integrations login tidal"
                )
            self._session = session
        return self._session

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

        queries = search_queries(track.artist, track.title)
        if budget:
            budget.take(len(queries))
        session = self.session()
        seen: dict[object, Any] = {}
        for query in queries:
            results = session.search(query, models=[tidalapi.media.Track], limit=10)
            for found in results.get("tracks", []) if isinstance(results, dict) else []:
                seen.setdefault(getattr(found, "id", None), found)
        return [
            Candidate(
                external_id=str(found.id),
                url=track_url(found),
                title=getattr(found, "name", "") or "",
                artists=track_artist_names(found),
                version=getattr(found, "version", "") or "",
                artwork_url=artwork_url(getattr(found, "album", None)),
                embed_url=f"https://embed.tidal.com/tracks/{found.id}"
                if str(found.id).isdigit()
                else None,
            )
            for found in seen.values()
        ]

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

    def sync(self, ordered_ids: list[str], name: str, dry_run: bool = False) -> dict:
        """Make the named playlist hold exactly these track IDs, in order."""
        session = self.session()
        playlist = next((p for p in session.user.playlists() if p.name == name), None)
        current = [str(track.id) for track in playlist.tracks_paginated()] if playlist else []
        to_add = [tidal_id for tidal_id in ordered_ids if tidal_id not in current]
        to_remove = [tidal_id for tidal_id in current if tidal_id not in ordered_ids]
        if not dry_run and (to_add or to_remove):
            if playlist is None:
                playlist = session.user.create_playlist(name, "Crate Digger review queue")
            if to_remove:
                playlist.delete_by_id(to_remove)
            if to_add:
                playlist.add(to_add)
        return {
            "playlist": name,
            "added": len(to_add),
            "removed": len(to_remove),
            "size": len(ordered_ids),
        }
