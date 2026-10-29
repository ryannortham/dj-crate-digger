"""Tracklist equivalence delegated to source plugins, preserving all stored IDs."""

from collections import defaultdict


def canonical_url(source: str, url: str) -> str:
    from crate_digger.discovery.source import TracklistSource
    from crate_digger.integrations import REGISTRY

    plugin = REGISTRY.plugins.get(("source", source))
    return plugin.canonical_url(url) if plugin and issubclass(plugin, TracklistSource) else url


class TracklistIdentity:
    def __init__(self, rows):
        self.representative = {}
        self.groups = defaultdict(list)
        self.conflicts = []
        buckets = defaultdict(list)
        for row in rows:
            buckets[(row["source"], canonical_url(row["source"], row["url"]))].append(row)
        for bucket in buckets.values():
            # Different editions/kinds on one URL need investigation, never silent union.
            variants = {(r["kind"], r["feed"], r["recorded_at"]) for r in bucket}
            conflict = len(variants) > 1
            if conflict:
                self.conflicts.append(sorted(r["id"] for r in bucket))
            for row in bucket:
                representative = row["id"] if conflict else min(r["id"] for r in bucket)
                self.representative[row["id"]] = representative
                self.groups[representative].append(row["id"])
