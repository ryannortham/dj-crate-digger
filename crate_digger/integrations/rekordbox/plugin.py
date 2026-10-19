"""rekordbox as a collection: a copied master.db through pyrekordbox, or the XML export."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import Field

from crate_digger.collection.source import CollectionRead, CollectionSource
from crate_digger.integrations.rekordbox.library import (
    RekordboxTrack,
    parse_history,
    parse_master_db,
    parse_xml,
)
from crate_digger.integrations.rekordbox.source import select_rekordbox_source
from crate_digger.models.owned import OwnedTrack
from crate_digger.plugins import LOCAL, PluginConfig
from crate_digger.text.normalise import clean_token

# rekordbox installs a sampler pack of Loopmasters loops alongside the owner's music.
SAMPLER_ARTISTS = {"loopmasters", "rekordbox"}
SAMPLER_GENRES = {"loop samples"}


class RekordboxConfig(PluginConfig):
    # auto: the newest healthy master*.db, falling back to the XML export.
    mode: Literal["auto", "master_db", "xml"] = "auto"
    db_dir: Path = Field(default_factory=lambda: Path.home() / "Library" / "Pioneer" / "rekordbox")
    xml_path: Path = Field(
        default_factory=lambda: Path.home() / "Music" / "rekordbox" / "export.xml"
    )
    # Databases are copied here before opening, so the originals are never opened.
    copy_dir: Path = LOCAL / "rekordbox"
    skip_sampler: bool = True


def _stars(rating: int) -> int:
    # rekordbox XML stores ratings as 0-255 in steps of 51; the database uses 0-5.
    return round(rating / 51) if rating > 5 else rating


def _is_sampler(track: RekordboxTrack) -> bool:
    return clean_token(track.artist) in SAMPLER_ARTISTS or (
        clean_token(track.genre or "") in SAMPLER_GENRES
    )


class Rekordbox(CollectionSource):
    name = "rekordbox"
    label = "rekordbox"
    capabilities = ("genre", "bpm", "key", "year", "date_added", "play_count", "rating", "history")
    config_model = RekordboxConfig
    moved_keys = {"rekordbox": "collections.rekordbox, with `source` renamed to `mode`"}
    config: RekordboxConfig

    def describe(self) -> str:
        if self.config.mode == "xml":
            return f"the XML export {self.config.xml_path}"
        text = f"the newest healthy master*.db in {self.config.db_dir}, copied first"
        if self.config.mode == "auto":
            text += f", or the XML export {self.config.xml_path}"
        return text

    def health(self) -> list[str]:
        db_dir = self.config.db_dir
        has_db = self.config.mode != "xml" and (
            (db_dir / "master.db").is_file() or any(db_dir.glob("master.backup*.db"))
        )
        has_xml = self.config.mode != "master_db" and self.config.xml_path.is_file()
        if has_db or has_xml:
            return []
        return [
            f"No rekordbox library found: expected {self.describe()}. Set "
            "collections.rekordbox in config.yaml, or disable it."
        ]

    def read(self) -> CollectionRead:
        kind, readable, original = select_rekordbox_source(self.config)
        tracks = parse_master_db(readable) if kind == "master_db" else parse_xml(readable)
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
                    rating=_stars(track.rating),
                    source_id=track.source_id,
                    credits=track.credits,
                )
                for track in tracks
            ],
            f"{kind}: {original}",
            history=parse_history(readable) if kind == "master_db" else None,
            library_id=str(self.config.db_dir.expanduser().resolve())
            if kind == "master_db"
            else None,
        )
