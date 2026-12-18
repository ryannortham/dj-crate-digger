"""Optional full-playback capability; credentials and media locations stay with the provider."""

import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field


class PlaybackUnavailable(Exception):
    """A safe, user-facing playback failure without upstream credentials or URLs."""


def validate_range(value: str | None) -> None:
    if value is None:
        return
    match = re.fullmatch(r"bytes=(\d*)-(\d*)", value)
    if not match or not any(match.groups()):
        raise ValueError("Use one byte range")
    start, end = match.groups()
    if len(start) > 20 or len(end) > 20 or (start and end and int(start) > int(end)):
        raise ValueError("Invalid byte range")


@dataclass
class PlaybackResponse:
    status: int
    headers: dict[str, str]
    chunks: Iterator[bytes] = field(repr=False)
    close: Callable[[], None] = field(repr=False)
    provider: str = ""
    label: str = ""
    mode: str = "full"
    format: str = "audio"
    attribution: dict[str, str] = field(default_factory=dict)
    complete: Callable[[], bool] | None = field(default=None, repr=False)
    codec: str | None = None
    cache_identity: tuple[str, str] | None = field(default=None, repr=False)


class PlaybackSource:
    """An enabled provider can relay a stored match, never an arbitrary client-supplied URL."""

    playback_mode = "full"

    def playback(self, external_id: str, byte_range: str | None = None) -> PlaybackResponse:
        raise NotImplementedError


@dataclass(frozen=True)
class PreparedFile:
    """Server-only opener for a validated media location. Never holds an open connection."""

    codec: str
    open: Callable[[str | None], PlaybackResponse] = field(repr=False)


class FilePlaybackSource(PlaybackSource):
    def playback_cache_identity(self) -> str | None:
        """Fingerprint the credentials authorising this file, or disable reuse."""
        return None

    def prepare_file(self, external_id: str) -> PreparedFile:
        raise NotImplementedError

    def playback(self, external_id: str, byte_range: str | None = None) -> PlaybackResponse:
        validate_range(byte_range)
        return self.prepare_file(external_id).open(byte_range)


class HLSPlaybackSource(PlaybackSource):
    """Relays opaque resources discovered in a provider's prepared HLS playlists."""

    def playback_cache_identity(self) -> str | None:
        """Opt into short-lived relay buffering with a credential-scoped identity."""
        return None

    def playback_resource(
        self, external_id: str, resource: str, byte_range: str | None = None
    ) -> PlaybackResponse:
        raise NotImplementedError


@dataclass(frozen=True)
class ManagedPlayback:
    """A public catalogue identifier for a registered client player, never a media URL."""

    provider: str
    label: str
    mode: str
    media_id: str

    def __post_init__(self):
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,256}", self.media_id):
            raise PlaybackUnavailable("Invalid catalogue identifier.")


class ManagedPlaybackSource(PlaybackSource):
    """Provider-owned playback. Implementations must return only a public catalogue ID."""

    def playback_id(self, external_id: str) -> str:
        raise NotImplementedError

    def playback(self, external_id: str, byte_range: str | None = None) -> PlaybackResponse:
        raise PlaybackUnavailable("This provider requires its own player.")
