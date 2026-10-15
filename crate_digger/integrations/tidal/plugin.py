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
from crate_digger.providers.provider import Candidate, PlaylistTarget, Provider, ProviderConfig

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


class Tidal(Provider, PlaylistTarget):
    name = "tidal"
    label = "Tidal"
    capabilities = ("links", "playlist", "login")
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
        import tidalapi

        session = self.session()
        seen: dict[object, Any] = {}
        for query in search_queries(track.artist, track.title):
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
            )
            for found in seen.values()
        ]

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
