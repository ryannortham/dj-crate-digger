"""rekordbox as a collection: a copied master.db through pyrekordbox."""

from __future__ import annotations

from pathlib import Path

from pydantic import Field

from crate_digger.collection.source import CollectionRead, CollectionSource
from crate_digger.integrations.rekordbox.library import (
    RekordboxTrack,
    parse_history,
    parse_master_db,
)
from crate_digger.integrations.rekordbox.source import select_rekordbox_source
from crate_digger.models.owned import OwnedTrack
from crate_digger.plugins import LOCAL, PluginConfig
from crate_digger.text.normalise import clean_token

# rekordbox installs a sampler pack of Loopmasters loops alongside the owner's music.
SAMPLER_ARTISTS = {"loopmasters", "rekordbox"}
SAMPLER_GENRES = {"loop samples"}


class RekordboxConfig(PluginConfig):
    db_dir: Path = Field(default_factory=lambda: Path.home() / "Library" / "Pioneer" / "rekordbox")
    # Databases are copied here before opening, so the originals are never opened.
    copy_dir: Path = LOCAL / "rekordbox"
    skip_sampler: bool = True


def _is_sampler(track: RekordboxTrack) -> bool:
    return clean_token(track.artist) in SAMPLER_ARTISTS or (
        clean_token(track.genre or "") in SAMPLER_GENRES
    )


class Rekordbox(CollectionSource):
    name = "rekordbox"
    label = "rekordbox"
    setup_description = "Read your rekordbox database to recognise the tracks you already own."
    check_description = "Opens a database copy and checks that your library can be read."
    setup_fields = {
        "db_dir": (
            "Database folder",
            "The rekordbox folder containing master.db. The newest healthy database is copied before reading.",
        ),
        "skip_sampler": ("Ignore bundled sampler tracks", "Skip the included Loopmasters samples."),
    }
    capabilities = ("genre", "bpm", "key", "year", "date_added", "play_count", "rating", "history")
    config_model = RekordboxConfig
    moved_keys = {"rekordbox": "collections.rekordbox"}
    config: RekordboxConfig

    def describe(self) -> str:
        return f"the newest healthy master*.db in {self.config.db_dir}, copied first"

    def health(self) -> list[str]:
        db_dir = self.config.db_dir
        if (db_dir / "master.db").is_file() or any(db_dir.glob("master.backup*.db")):
            return []
        return [
            f"No rekordbox library found: expected {self.describe()}. Set "
            "collections.rekordbox in config.yaml, or disable it."
        ]

    def check(self) -> str:
        result = self.read()
        return f"Database readable. Found {len(result.tracks):,} tracks."

    def read(self) -> CollectionRead:
        readable, original = select_rekordbox_source(self.config)
        tracks = parse_master_db(readable)
        if self.config.skip_sampler:
            tracks = [track for track in tracks if not _is_sampler(track)]
        return CollectionRead(
            [
                OwnedTrack(
                    collection=self.name,
                    artist=track.artist,
                    title=track.title,
                    location=track.location,
                    genre=track.genre,
                    bpm=track.bpm,
                    key=track.key,
                    year=track.year,
                    date_added=track.date_added,
                    play_count=track.play_count,
                    rating=track.rating,
                    source_id=track.source_id,
                    credits=track.credits,
                )
                for track in tracks
            ],
            f"master_db: {original}",
            history=parse_history(readable),
            library_id=str(self.config.db_dir.expanduser().resolve()),
        )
