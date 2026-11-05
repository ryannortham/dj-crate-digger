"""Collection membership uses the shared recording identity."""

from crate_digger.db.identity import TrackIdentity


def collection_matches(tracks: dict[int, dict]) -> dict[int, int]:
    return {t: owned for t, owned in TrackIdentity(tracks).owned.items() if not tracks[t]["owned"]}
