from __future__ import annotations

from typing import Any

from crate_digger.models import RekordboxTrack
from crate_digger.rekordbox import canonical_rekordbox_artist, split_rekordbox_artists


def _normalised_score(value: int | float, cap: int | float) -> float:
    if cap <= 0:
        return 0.0
    return min(float(value), float(cap)) / float(cap)


def calculate_artist_scores(
    tracks: list[RekordboxTrack],
    recent_track_window: int = 100,
    weights: dict[str, float] | None = None,
    caps: dict[str, int] | None = None,
) -> list[dict[str, Any]]:
    weights = weights or {
        "track_count": 55.0,
        "play_count": 25.0,
        "rating": 10.0,
        "lifetime": 10.0,
        "recency": 0.0,
    }
    caps = caps or {"track_count": 10, "play_count": 20, "rated_tracks": 3}
    recent_tracks = sorted(
        tracks,
        key=lambda track: (track.date_added or "", track.year or 0, track.artist, track.title),
        reverse=True,
    )[:recent_track_window]
    
    recent_track_ids = {id(track) for track in recent_tracks}
    recent_artists: set[str] = set()
    newest_recent_date = recent_tracks[0].date_added if recent_tracks else None
    
    for track in recent_tracks:
        for artist in split_rekordbox_artists(track.artist):
            canonical_artist = canonical_rekordbox_artist(artist)
            if canonical_artist:
                recent_artists.add(canonical_artist)
                
    scores: dict[str, dict[str, Any]] = {}
    for track in tracks:
        track_is_recent = id(track) in recent_track_ids
        for artist in split_rekordbox_artists(track.artist):
            canonical_artist = canonical_rekordbox_artist(artist)
            if not canonical_artist:
                continue
            score = scores.setdefault(
                canonical_artist,
                {
                    "canonical_artist": canonical_artist,
                    "display_artist": artist,
                    "track_count": 0,
                    "newest_added": None,
                    "newest_year": None,
                    "total_plays": 0,
                    "rated_tracks": 0,
                    "lifetime_track_count": 0,
                    "lifetime_total_plays": 0,
                    "lifetime_rated_tracks": 0,
                    "in_recent_window": canonical_artist in recent_artists,
                    "in_newest_recent_date": False,
                },
            )
            score["lifetime_track_count"] = int(score["lifetime_track_count"]) + 1
            score["lifetime_total_plays"] = (
                int(score["lifetime_total_plays"]) + track.play_count
            )
            if track_is_recent:
                score["track_count"] = int(score["track_count"]) + 1
                score["total_plays"] = int(score["total_plays"]) + track.play_count
            if track.rating > 0:
                score["lifetime_rated_tracks"] = int(score["lifetime_rated_tracks"]) + 1
                if track_is_recent:
                    score["rated_tracks"] = int(score["rated_tracks"]) + 1
            if track.date_added and (
                not score["newest_added"] or track.date_added > str(score["newest_added"])
            ):
                score["newest_added"] = track.date_added
            if track.year and (
                not score["newest_year"] or track.year > int(score["newest_year"])
            ):
                score["newest_year"] = track.year
            if canonical_artist in recent_artists:
                score["in_recent_window"] = True
            if newest_recent_date and track.date_added == newest_recent_date:
                score["in_newest_recent_date"] = True
                
    for score in scores.values():
        score["priority_score"] = round(
            _normalised_score(int(score["track_count"]), caps["track_count"])
            * weights["track_count"]
            + _normalised_score(int(score["total_plays"]), caps["play_count"])
            * weights["play_count"]
            + _normalised_score(int(score["rated_tracks"]), caps["rated_tracks"])
            * weights["rating"]
            + _normalised_score(int(score["lifetime_track_count"]), caps["track_count"])
            * weights.get("lifetime", 0.0)
            + (1.0 if score["in_newest_recent_date"] else 0.0) * weights["recency"],
            2,
        )
        
    return list(scores.values())
