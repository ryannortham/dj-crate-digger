from __future__ import annotations

import warnings
from collections.abc import Callable
from typing import Any, cast

from rapidfuzz import fuzz

from crate_digger.config import TidalConfig
from crate_digger.db import Database
from crate_digger.normalise import canonical_key
from crate_digger.presentation import print_line
from crate_digger.track_utils import extract_title_credits

warnings.filterwarnings("ignore", category=DeprecationWarning, module="tidalapi.*")


class TidalLoader:
    def __init__(self, config: TidalConfig, db: Database):
        self.config = config
        self.db = db

    def authenticate(self) -> None:
        import tidalapi

        self.config.session_path.parent.mkdir(parents=True, exist_ok=True)
        session = tidalapi.Session()
        session.login_oauth_simple(fn_print=self._print_auth_link)
        self._save_session(session)

    @staticmethod
    def _print_auth_link(message: str) -> None:
        url = next((part for part in message.split() if part.startswith("https://")), "")
        if url:
            print_line(message.replace(url, f"[link={url}]{url}[/link]"))
            return
        print_line(message)

    def sync(self, dry_run: bool = False) -> int:
        import tidalapi

        desired = self.db.tidal.saved_playlist_candidates(
            self.config.playlist_max_tracks, self.config.playlist_retention_days
        )
        if dry_run:
            return sum(not self.db.tidal.active_playlist_entry(int(row["id"])) for row in desired)
        session = tidalapi.Session()
        if not self._load_session(session):
            raise RuntimeError("Tidal session missing or expired. Run crate-digger tidal-auth.")
        user = session.user
        playlist = self._playlist(session, user)
        added = 0
        errors: list[str] = []
        desired_ids = {int(row["id"]) for row in desired}
        for row in desired:
            if self.db.tidal.active_playlist_entry(int(row["id"])):
                continue
            try:
                tidal_track_id = row["tidal_track_id"]
                if not tidal_track_id:
                    result = self._best_match(session, row["artist"], row["title"])
                    if not result or result[1] < self.config.match_threshold:
                        continue
                    tidal_track, score = result
                    typed_track = cast(Any, tidal_track)
                    tidal_track_id = str(typed_track.id)
                    tidal_artist = ", ".join(self._track_artist_names(tidal_track))
                    tidal_title = getattr(tidal_track, "name", "")
                    album = getattr(tidal_track, "album", None)
                    self.db.tidal.save_tidal_match(
                        row["id"],
                        tidal_track_id,
                        tidal_artist,
                        tidal_title,
                        self._track_url(tidal_track),
                        album.image(320) if album else None,
                        score,
                    )
                result = playlist.add([tidal_track_id])
                if result is False:
                    raise RuntimeError("Tidal rejected playlist add")
                self.db.tidal.save_playlist_entry(row["id"], tidal_track_id, str(playlist.id))
                added += 1
            except Exception as error:
                errors.append(f"add {row['artist']} - {row['title']}: {error}")
        for entry in self.db.tidal.active_playlist_entries(str(playlist.id)):
            if int(entry["candidate_id"]) in desired_ids:
                continue
            try:
                result = playlist.remove_by_id(str(entry["tidal_track_id"]))
                if result is False:
                    raise RuntimeError("track was not present or removal was rejected")
                self.db.tidal.mark_playlist_entry_removed(int(entry["id"]))
            except Exception as error:
                errors.append(f"remove Tidal track {entry['tidal_track_id']}: {error}")
        if errors:
            raise RuntimeError("Tidal sync partially failed: " + "; ".join(errors))
        return added

    def lookup_candidates(
        self,
        candidate_ids: list[int],
        dry_run: bool = False,
        progress: Callable[[str, dict[str, object]], None] | None = None,
        force: bool = False,
    ) -> int:
        import tidalapi

        rows = self._lookup_rows(candidate_ids, force=force, mutate=not dry_run)
        if dry_run:
            return len(rows)
        if not rows:
            return 0
        session = tidalapi.Session()
        if not self._load_session(session):
            raise RuntimeError("Tidal session missing or expired. Run crate-digger tidal-auth.")
        matched = 0
        for index, row in enumerate(rows, start=1):
            if not force and not self.db.tidal.can_search_tidal(
                row["id"], self.config.tidal_search_cooldown_days
            ):
                self._progress(
                    progress,
                    "candidate_skipped",
                    index=index,
                    total=len(rows),
                    artist=row["artist"],
                    title=row["title"],
                )
                continue

            self._progress(
                progress,
                "candidate_start",
                index=index,
                total=len(rows),
                artist=row["artist"],
                title=row["title"],
            )
            try:
                result = self._best_match(session, row["artist"], row["title"])
            except Exception as error:
                self._progress(
                    progress,
                    "candidate_error",
                    index=index,
                    total=len(rows),
                    artist=row["artist"],
                    title=row["title"],
                    error=str(error),
                )
                raise RuntimeError(
                    f"Tidal lookup failed for {row['artist']} - {row['title']}: {error}"
                ) from error
            if not result:
                self.db.tidal.save_tidal_search_attempt(row["id"])
                self._progress(
                    progress,
                    "candidate_miss",
                    index=index,
                    total=len(rows),
                    artist=row["artist"],
                    title=row["title"],
                )
                continue
            tidal_track, score = result
            if score < self.config.match_threshold:
                self.db.tidal.save_tidal_search_attempt(row["id"])
                self._progress(
                    progress,
                    "candidate_rejected",
                    index=index,
                    total=len(rows),
                    artist=row["artist"],
                    title=row["title"],
                    score=score,
                )
                continue

            self.db.tidal.clear_tidal_search_attempts(row["id"])
            tidal_artist = ", ".join(self._track_artist_names(tidal_track))
            tidal_title = getattr(tidal_track, "name", "")
            album = getattr(tidal_track, "album", None)
            album_art_url = album.image(320) if album else None
            self.db.tidal.save_tidal_match(
                row["id"],
                str(cast(Any, tidal_track).id),
                tidal_artist,
                tidal_title,
                self._track_url(tidal_track),
                album_art_url,
                score,
            )
            matched += 1
            self._progress(
                progress,
                "candidate_matched",
                index=index,
                total=len(rows),
                artist=row["artist"],
                title=row["title"],
                tidal_artist=tidal_artist,
                tidal_title=tidal_title,
                score=score,
            )
        return matched

    def _lookup_rows(
        self, candidate_ids: list[int], force: bool = False, mutate: bool = True
    ) -> list[Any]:
        rows: list[Any] = []
        for row in self.db.candidates.candidate_rows_by_ids(candidate_ids):
            if not row["tidal_track_id"]:
                rows.append(row)
                continue

            if force:
                if mutate:
                    self.db.tidal.delete_tidal_match(row["id"])
                rows.append(row)
                continue

            # Pass existing artist names for accurate re-verification
            tidal_artists = (row["tidal_artist"] or "").split(", ")
            if self._version_credits_match(row["title"], row["tidal_title"] or "", tidal_artists):
                continue

            if mutate:
                self.db.tidal.delete_tidal_match(row["id"])
            rows.append(row)
        return rows

    @staticmethod
    def _progress(
        progress: Callable[[str, dict[str, object]], None] | None,
        event: str,
        **payload: object,
    ) -> None:
        if progress:
            progress(event, payload)

    def _playlist(self, session: Any, user: Any) -> Any:
        playlists = user.playlists()  # type: ignore[attr-defined]
        for playlist in playlists:
            if playlist.name == self.config.playlist_name:
                return playlist
        return user.create_playlist(
            self.config.playlist_name, "Automated crate digging review queue"
        )  # type: ignore[attr-defined]

    def _load_session(self, session: object) -> bool:
        legacy_method = getattr(session, "load_session_file", None)
        if legacy_method:
            return bool(legacy_method(str(self.config.session_path)))
        path_method = getattr(session, "load_session_from_file", None)
        if path_method:
            return bool(path_method(self.config.session_path))
        return False

    def _save_session(self, session: object) -> None:
        legacy_method = getattr(session, "save_session_file", None)
        if legacy_method:
            legacy_method(str(self.config.session_path))
            return
        path_method = getattr(session, "save_session_to_file", None)
        if path_method:
            path_method(self.config.session_path)
            return
        raise RuntimeError("Installed tidalapi version cannot save sessions to file")

    def _best_match(self, session: object, artist: str, title: str) -> tuple[object, int] | None:
        import tidalapi

        _, _, target = canonical_key(artist, title)
        track_model = self._track_model_class(tidalapi)

        seen: dict[object, object] = {}
        for query in self._search_queries(artist, title):
            results = session.search(query, models=[track_model], limit=10)  # type: ignore[attr-defined]
            tracks = results.get("tracks", []) if isinstance(results, dict) else []

            for track in tracks:
                track_id = getattr(track, "id", None)
                if track_id is not None and track_id not in seen:
                    seen[track_id] = track

        best: tuple[object, int] | None = None
        for track in seen.values():
            track_title = getattr(track, "name", "")
            track_version = getattr(track, "version", "") or ""
            full_tidal_title = f"{track_title} - {track_version}".strip()

            all_artists = self._track_artist_names(track)

            if not self._version_credits_match(title, full_tidal_title, all_artists):
                continue

            joined = ", ".join(all_artists)
            _, _, candidate = canonical_key(joined, full_tidal_title)
            score = int(fuzz.token_set_ratio(target, candidate))

            if best is None or score > best[1]:
                best = (track, score)

        return best

    @staticmethod
    def _track_model_class(tidalapi: object) -> object:
        media = getattr(tidalapi, "media", None)
        if media is not None:
            track_model = getattr(media, "Track", None)
            if track_model is not None:
                return track_model
        track_model = getattr(tidalapi, "Track", None)
        if track_model is not None:
            return track_model
        return type("Track", (), {})

    @staticmethod
    def _search_queries(artist: str, title: str) -> list[str]:
        """Return search query variants that improve Tidal recall."""
        import re

        queries = []
        # Main artist
        # Generate primary artist + title, then adding featured artists separately
        main_artist = re.split(r"\s*[&,]\s*| ft\. | feat\. ", artist, flags=re.I)[0].strip()

        # Helper to clean artist name
        def clean(a: str) -> str:
            return re.sub(r"\s*&\s*", " ", a).strip()

        queries = [
            f"{artist} {title}",
            f"{main_artist} {title}",
            f"{clean(artist)} {title}",
            f"{clean(main_artist)} {title}",
            f"{main_artist} {re.sub(r'\(.*\)', '', title).strip()}",  # noqa: E501
        ]

        # Deduplicate
        unique_queries = []
        for q in queries:
            if q not in unique_queries:
                unique_queries.append(q)

        return unique_queries

    @staticmethod
    def _track_artist_names(track: object) -> list[str]:
        """Return all artist names for a Tidal track object."""
        artists_list = getattr(track, "artists", None)
        if artists_list:
            names = [getattr(a, "name", "") for a in artists_list]
            names = [n for n in names if n]
            if names:
                return names
        primary = getattr(track, "artist", None)
        name = getattr(primary, "name", "") if primary else ""
        return [name] if name else []

    @staticmethod
    def _version_credits_match(
        target_title: str, tidal_title: str, tidal_artists: list[str] | None = None
    ) -> bool:
        target_credits = extract_title_credits(target_title)
        if not target_credits:
            return True

        tidal_credits = extract_title_credits(tidal_title)

        target_terms = {
            (canonical_key(artist, "", split_artist_joiners=False)[0], credit_type)
            for artist, credit_type in target_credits
        }

        tidal_terms = {
            (canonical_key(artist, "", split_artist_joiners=False)[0], credit_type)
            for artist, credit_type in tidal_credits
        }

        if target_terms & tidal_terms:
            return True

        for artist in tidal_artists or []:
            for target_artist, credit_type in target_credits:
                if credit_type in ["remix", "edit", "rework", "flip", "refix"] and (
                    fuzz.token_set_ratio(
                        canonical_key(artist, "", split_artist_joiners=False)[0],
                        canonical_key(target_artist, "", split_artist_joiners=False)[0],
                    )
                    > 90
                ):
                    return True

        return False

    @staticmethod
    def _track_url(track: object) -> str:
        for attribute in ("url", "share_url", "tidal_url"):
            value = getattr(track, attribute, None)
            if value:
                return str(value)
        return f"https://tidal.com/browse/track/{track.id}"  # type: ignore[attr-defined]

    def sync_entity_metadata(
        self,
        entity_name: str,
        progress: Callable[[str, dict[str, object]], None] | None = None,
    ) -> tuple[str | None, str | None]:
        import re

        import tidalapi

        session = tidalapi.Session()
        if not self._load_session(session):
            raise RuntimeError("Tidal session missing or expired. Run crate-digger tidal-auth.")

        # Search for artist - try multiple variations
        queries = [
            entity_name,
            entity_name.split()[0],  # Just the first word
            re.sub(r"\s*&\s*", " ", entity_name).strip(),
        ]
        # Deduplicate
        queries = list(dict.fromkeys(queries))

        artist = None
        best_score = 0

        for query in queries:
            results = session.search(query, models=[tidalapi.Artist], limit=5)
            artists = results.get("artists", []) if isinstance(results, dict) else []
            for candidate in artists:
                # Use rapidfuzz to find best match name similarity
                score = int(
                    fuzz.token_set_ratio(entity_name.casefold(), str(candidate.name).casefold())
                )
                if score > best_score:
                    best_score = score
                    artist = candidate

        if artist and best_score < 80:
            artist = None

        if not artist:
            from crate_digger.presentation import print_line

            print_line(f"      [red]DEBUG: Tidal search returned no artists for: {entity_name}[/]")
            return None, None

        # Get artist details for photo
        # tidalapi might not have a direct .artist() method on session, need to check structure
        # Assuming typical tidalapi structure where we can get image from artist object
        tidal_url = getattr(artist, "share_url", getattr(artist, "listen_url", None))
        # Often image is available via .image(size)
        image_url = artist.image(320) if hasattr(artist, "image") else None

        return str(tidal_url) if tidal_url else None, image_url
