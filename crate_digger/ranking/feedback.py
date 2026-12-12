"""Bounded, immediate review deltas around frozen song assessments; no judge calls."""

from crate_digger.ranking import artists

VERSION = "local-review-deltas-v1"
PRODUCER_LIMIT = 0.5
SELECTOR_LIMIT = 0.25


def live_snapshot(corpus, collection_snapshot=None):
    """Use current resolved votes, retaining frozen collection facts for person details."""
    records = {
        r["track_id"]: r | {"review": None}
        for r in (collection_snapshot or {}).get("recordings", [])
        if r["copies"]
    }
    for tid, verdict in corpus.review_labels.items():
        if verdict not in ("up", "down"):
            continue
        records[tid] = {
            "track_id": tid,
            "members": list(corpus.identity.members(tid)),
            "review": verdict,
            "roles": artists.candidate(corpus, tid),
            "copies": records.get(tid, {}).get("copies", []),
        }
    return {
        "people": {str(pid): name for pid, name in corpus.people.items()},
        "recordings": list(records.values()),
    }


def frozen_snapshot(corpus, activity_snapshot):
    """Recover baseline role votes from the exact frozen song context, including retained assessments."""
    records = []
    for row in (activity_snapshot or {}).get("recordings", []):
        if row["review"] not in ("up", "down"):
            continue
        credits = [
            (corpus.people_by_name[c["name"]], c["role"])
            for c in row["credits"]
            if c["name"] in corpus.people_by_name
        ]
        records.append(
            {
                "track_id": row["track_id"],
                "members": row["members"],
                "review": row["review"],
                "roles": {
                    "producer": sorted(artists.relevant_makers(credits, row["title"])),
                    "selector": [
                        corpus.people_by_name[name]
                        for name in row["selectors"]
                        if name in corpus.people_by_name
                    ],
                },
                "copies": [],
            }
        )
    return {"people": {str(p): n for p, n in corpus.people.items()}, "recordings": records}


class LocalFeedback:
    def __init__(self, corpus, activity_snapshot, adjustments):
        self.corpus = corpus
        self.current = live_snapshot(corpus)
        self.baseline = frozen_snapshot(corpus, activity_snapshot)
        self.adjustments = adjustments
        self.adjusted = {(r["person_id"], r["role"]) for r in adjustments}
        self.represented = {
            m
            for snapshot in (self.current, self.baseline)
            for r in snapshot["recordings"]
            for m in r["members"]
        }
        self._current_profiles = {}
        self._profiles = {}
        self._baselines = {}

    def profiles(self, track_id, baseline=None):
        excluded = tuple(self.corpus.identity.members(track_id))
        frozen, members = self.baseline, set()
        if baseline:
            if baseline[0] not in self._baselines:
                snapshot = frozen_snapshot(self.corpus, baseline[1])
                self._baselines[baseline[0]] = (
                    snapshot,
                    {m for row in snapshot["recordings"] for m in row["members"]},
                )
            frozen, members = self._baselines[baseline[0]]
        key = (
            baseline[0] if baseline else None,
            excluded
            if self.represented.intersection(excluded) or members.intersection(excluded)
            else (),
        )
        if key not in self._profiles:
            current_key = excluded if self.represented.intersection(excluded) else ()
            if current_key not in self._current_profiles:
                self._current_profiles[current_key] = artists.profile(
                    self.current, self.adjustments, current_key
                )["people"]
            self._profiles[key] = (
                self._current_profiles[current_key],
                artists.profile(frozen, excluded=excluded)["people"],
            )
        return self._profiles[key]

    def detail(self, track_id, baseline=None):
        current, baseline = self.profiles(track_id, baseline)
        result = {}
        for role, people in artists.candidate(self.corpus, track_id).items():
            rows = []
            for pid in people:
                value = current.get(pid, {}).get("roles", {}).get(role, {}).get("value", 0.0)
                frozen = baseline.get(pid, {}).get("roles", {}).get(role, {}).get("value", 0.0)
                rows.append(
                    {
                        "person_id": pid,
                        "name": self.corpus.people[pid],
                        "current": value,
                        "frozen": frozen,
                        "delta": value - frozen,
                    }
                )
            result[role] = rows
        return result

    def contributions(self, track_id, baseline=None):
        detail = self.detail(track_id, baseline)
        producers = detail["producer"]
        production = sum(r["delta"] for r in producers) / max(len(producers), 1)
        selection = sum(r["delta"] for r in detail["selector"])
        return {
            "producer_feedback": PRODUCER_LIMIT * max(-1.0, min(1.0, production)),
            "selector_feedback": SELECTOR_LIMIT * max(-1.0, min(1.0, selection)),
        }

    def preference_adjustment(self, matches, role):
        """Manual tuning replaces that person's old offset, preserving its block separately."""
        affinity_role = "selector" if role == "dj" else "producer"
        adjustments = getattr(self.corpus.settings, f"{role}_adjustments")
        return sum(
            adjustments.get(m["preference"], 0.0)
            for m in matches
            if (self.corpus.people_by_name[m["name"]], affinity_role) not in self.adjusted
        )
