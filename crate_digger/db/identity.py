"""Derived equivalence shared by ranking, reads and discovery. IDs are never deleted."""

from __future__ import annotations

import sqlite3
from collections import defaultdict
from functools import lru_cache
from itertools import combinations

from rapidfuzz import fuzz

from crate_digger.text.normalise import normalise_artist
from crate_digger.text.recordings import recording_title

_artist_key = lru_cache(maxsize=32768)(normalise_artist)


class TrackIdentity:
    def __init__(self, tracks: dict[int, dict]):
        self.tracks = tracks
        self.representative = {t: t for t in tracks}
        self.ambiguous: list[list[int]] = []
        buckets = defaultdict(list)
        for t, track in tracks.items():
            title = recording_title(track["title"])
            if title[0]:
                buckets[title].append(t)
        for bucket in buckets.values():
            if len(bucket) < 2:
                continue
            artists = {t: _artist_key(tracks[t]["artist"]) for t in bucket}
            bucket = [t for t in bucket if artists[t]]
            neighbours = {t: {t} for t in bucket}
            for left, right in combinations(bucket, 2):
                if fuzz.token_set_ratio(artists[left], artists[right]) >= 92:
                    neighbours[left].add(right)
                    neighbours[right].add(left)
            remaining = set(bucket)
            while remaining:
                component, pending = set(), {min(remaining)}
                while pending:
                    t = pending.pop()
                    component.add(t)
                    pending.update(neighbours[t] - component)
                remaining -= component
                # A matches A&B and B matches A&B does not make A and B the same artist.
                if any(neighbours[t] != component for t in component):
                    self.ambiguous.append(sorted(component))
                    continue
                for t in component:
                    self.representative[t] = min(component)
        self.groups: dict[int, list[int]] = defaultdict(list)
        for t in sorted(tracks):
            self.groups[self.representative[t]].append(t)
        self.owned = {}
        for group in self.groups.values():
            copies = [t for t in group if tracks[t]["owned"]]
            if copies:
                self.owned.update({t: min(copies) for t in group})

    @classmethod
    def load(cls, conn: sqlite3.Connection) -> TrackIdentity:
        return cls({r["id"]: dict(r) for r in conn.execute("SELECT * FROM tracks ORDER BY id")})

    def members(self, track_id: int) -> list[int]:
        return self.groups[self.representative[track_id]]

    def reviews(self, rows) -> tuple[dict[int, str], list[dict]]:
        """Conflicting labels stay excluded from learning and are reported, never overwritten."""
        labels = defaultdict(dict)
        for row in rows:
            labels[self.representative[row["track_id"]]][row["track_id"]] = row["verdict"]
        resolved, conflicts = {}, []
        for representative, values in labels.items():
            if len(set(values.values())) > 1:
                conflicts.append({"track_id": representative, "reviews": dict(values)})
            else:
                resolved[representative] = next(iter(values.values()))
        return resolved, conflicts

    def describe(self, track_id: int) -> dict:
        return {
            "representative_id": self.representative[track_id],
            "equivalent_ids": self.members(track_id),
            "owned_track_id": self.owned.get(track_id),
            "reason": "same title/version and compatible artist credits",
        }
