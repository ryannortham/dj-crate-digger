"""Tidal matching and the review playlist. Only sync() changes the playlist."""

from __future__ import annotations

import re
import warnings
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from rapidfuzz import fuzz

from crate_digger.app.config import TidalConfig
from crate_digger.app.progress import Progress
from crate_digger.db import Database
from crate_digger.text.normalise import canonical_key, extract_title_credits
from crate_digger.text.timeutil import parse

warnings.filterwarnings("ignore", category=DeprecationWarning, module="tidalapi.*")

REMIX_KINDS = {"remix", "edit", "rework", "flip", "refix"}


def search_queries(artist: str, title: str) -> list[str]:
    """Query variants that improve Tidal recall."""
    main_artist = re.split(r"\s*[&,]\s*| ft\. | feat\. ", artist, flags=re.I)[0].strip()

    def clean(value: str) -> str:
        return re.sub(r"\s*&\s*", " ", value).strip()

    queries = [
        f"{artist} {title}",
        f"{main_artist} {title}",
        f"{clean(artist)} {title}",
        f"{clean(main_artist)} {title}",
        f"{main_artist} {re.sub(r'\(.*\)', '', title).strip()}",
    ]
    return list(dict.fromkeys(queries))


def _artist_key(name: str, duos: Sequence[str] = ()) -> str:
    return canonical_key(name, "", split_artist_joiners=False, duos=duos)[0]


def version_credits_match(
    target_title: str,
    tidal_title: str,
    tidal_artists: list[str] | None = None,
    duos: Sequence[str] = (),
) -> bool:
    """A remix or edit only matches a Tidal track carrying the same credit."""
    target_credits = extract_title_credits(target_title)
    if not target_credits:
        return True
    target_terms = {(_artist_key(artist, duos), kind) for artist, kind in target_credits}
    tidal_terms = {
        (_artist_key(artist, duos), kind) for artist, kind in extract_title_credits(tidal_title)
    }
    if target_terms & tidal_terms:
        return True
    return any(
        kind in REMIX_KINDS
        and fuzz.token_set_ratio(_artist_key(artist, duos), _artist_key(target, duos)) > 90
        for artist in tidal_artists or []
        for target, kind in target_credits
    )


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


class Tidal:
    def __init__(self, config: TidalConfig, duos: Sequence[str] = ()):
        self.config = config
        self.duos = tuple(duos)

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
        import tidalapi

        session = tidalapi.Session()
        if not self.config.session_path.exists() or not session.load_session_from_file(
            self.config.session_path
        ):
            raise RuntimeError("Tidal session missing or expired; run crate-digger tidal login")
        return session

    def best_match(self, session: Any, artist: str, title: str) -> tuple[Any, int] | None:
        import tidalapi

        target = canonical_key(artist, title, duos=self.duos)[2]
        seen: dict[object, Any] = {}
        for query in search_queries(artist, title):
            results = session.search(query, models=[tidalapi.media.Track], limit=10)
            for track in results.get("tracks", []) if isinstance(results, dict) else []:
                seen.setdefault(getattr(track, "id", None), track)
        best: tuple[Any, int] | None = None
        for track in seen.values():
            version = getattr(track, "version", "") or ""
            full_title = f"{getattr(track, 'name', '')} - {version}".strip(" -")
            artists = track_artist_names(track)
            if not version_credits_match(title, full_title, artists, self.duos):
                continue
            score = int(
                fuzz.token_set_ratio(
                    target, canonical_key(", ".join(artists), full_title, duos=self.duos)[2]
                )
            )
            if best is None or score > best[1]:
                best = (track, score)
        return best

    def match(
        self,
        db: Database,
        track_ids: list[int],
        force: bool = False,
        progress: Progress | None = None,
    ) -> dict:
        """Match tracks to Tidal, retrying misses only after the search cooldown."""
        cooldown = timedelta(days=self.config.search_cooldown_days)
        with db.connect() as conn:
            rows = [db.tracks.get(conn, track_id) for track_id in track_ids]
        due = [
            row
            for row in rows
            if row
            and not row["tidal_id"]
            and (
                force
                or not (checked := parse(row["tidal_checked_at"]))
                or checked + cooldown < datetime.now(UTC)
            )
        ]
        if not due:
            return {"checked": 0, "matched": 0}
        session = self.session()
        matched = 0
        for index, row in enumerate(due, start=1):
            result = self.best_match(session, row["artist"], row["title"])
            found = result if result and result[1] >= self.config.match_threshold else None
            with db.connect() as conn:
                db.tracks.set_tidal(
                    conn,
                    row["id"],
                    str(found[0].id) if found else None,
                    track_url(found[0]) if found else None,
                )
            matched += bool(found)
            if progress:
                progress(
                    "tidal_matched",
                    {
                        "done": index,
                        "total": len(due),
                        "track": f"{row['artist']} - {row['title']}",
                        "outcome": "matched" if found else "no match",
                    },
                )
        return {"checked": len(due), "matched": matched}

    def sync(
        self,
        db: Database,
        track_ids: list[int],
        dry_run: bool = False,
        progress: Progress | None = None,
    ) -> dict:
        """Make the review playlist hold exactly the matched tracks given, in queue order."""
        with db.connect() as conn:
            rows = [db.tracks.get(conn, track_id) for track_id in track_ids]
        desired = list(
            dict.fromkeys(str(row["tidal_id"]) for row in rows if row and row["tidal_id"])
        )[: self.config.playlist_max_tracks]
        session = self.session()
        playlist = next(
            (p for p in session.user.playlists() if p.name == self.config.playlist_name), None
        )
        current = [str(track.id) for track in playlist.tracks_paginated()] if playlist else []
        to_add = [tidal_id for tidal_id in desired if tidal_id not in current]
        to_remove = [tidal_id for tidal_id in current if tidal_id not in desired]
        if progress:
            progress(
                "tidal_playlist",
                {
                    "playlist": self.config.playlist_name,
                    "add": len(to_add),
                    "remove": len(to_remove),
                },
            )
        if not dry_run and (to_add or to_remove):
            if playlist is None:
                playlist = session.user.create_playlist(
                    self.config.playlist_name, "Crate Digger review queue"
                )
            if to_remove:
                playlist.delete_by_id(to_remove)
            if to_add:
                playlist.add(to_add)
        return {
            "playlist": self.config.playlist_name,
            "added": len(to_add),
            "removed": len(to_remove),
            "size": len(desired),
            "dry_run": dry_run,
        }
