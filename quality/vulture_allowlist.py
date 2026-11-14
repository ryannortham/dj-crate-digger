"""Reviewed external protocol/serialisation contracts that are accessed dynamically."""

from sqlite3 import Connection
from types import SimpleNamespace

from crate_digger.app.services import Services
from crate_digger.db.settings import TasteSettings
from crate_digger.integrations.beatport.plugin import BeatportConfig
from crate_digger.integrations.rekordbox.plugin import RekordboxConfig
from crate_digger.integrations.soundcloud.account import QuietLog
from crate_digger.interfaces.cli import commands
from crate_digger.models.owned import ListeningEntry
from crate_digger.models.tracklist import TrackRef
from crate_digger.plugins import ConfigModel
from crate_digger.providers.provider import Candidate

# SQLite sets this descriptor; Pydantic consumes model_config during class construction.
_ = (Connection.row_factory, ConfigModel.model_config)

# Stored settings remain editable by field name, including historical compatibility values.
_taste = TasteSettings()
_ = (
    _taste.fit_evidence_threshold,
    _taste.remixer_adjustments,
    _taste.queue_size,
    _taste.exploration_share,
    _taste.popularity_max_contribution,
    _taste.producer_adjustments,
    _taste.search_target_prior_sets,
)

# Dataclass fields cross IO boundaries through asdict() rather than attribute reads.
_track = TrackRef("", "")
_ = (_track.external_ids, _track.isrc, _track.released)
_candidate = Candidate("", "", "")
_ = _candidate.embed_url

# The runner dispatches action names; yt-dlp invokes its logger protocol.
_ = (
    Services.integrations_check,
    Services.digs_start,
    Services.assessments_retry,
    Services.artwork_enrich,
    Services.genres_enrich,
    Services.genres_recompute,
    QuietLog.debug,
    QuietLog.warning,
)
_ = BeatportConfig().artwork_fallback
# Retained so existing configuration files continue to validate.
_ = RekordboxConfig().skip_sampler
# Typer's groups[...].command decorators are dynamic.
_ = (
    commands.integrations_check,
    commands.digs_start,
    commands.artwork_enrich,
    commands.assessments_retry,
    commands.genres_enrich,
    commands.genres_recompute,
)
_entry = ListeningEntry("", "", "", 0)
_ = (_entry.entry_id, _entry.session_id, _entry.date_precision)

# TypedDict fields are read by string keys, including dynamically selected outcomes.
_genre_fields = SimpleNamespace()
_ = (_genre_fields.missed, _genre_fields.skipped_below_threshold, _genre_fields.taxonomy)


# Streamrip reads these settings in its isolated interpreter.
_streamrip = SimpleNamespace()
_ = (
    _streamrip.concurrency,
    _streamrip.max_connections,
    _streamrip.add_singles_to_folder,
    _streamrip.save_artwork,
    _streamrip.progress_bars,
)

# HTTPConnection owns sock; Starlette state and wire DTOs are consumed dynamically.
_protocol = SimpleNamespace()
_ = (
    _protocol.schema_version,
    _protocol.sock,
    _protocol.instance_key,
    _protocol.attempt_id,
    _protocol.certificate_pem,
)
_ = (commands.owner_setup_code, commands.owner_reset_password)
