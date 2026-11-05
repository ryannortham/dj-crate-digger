"""SoundCloud web-account sessions via yt-dlp's maintained SoundCloud extractor."""

from contextlib import contextmanager
from urllib.parse import urlsplit

from crate_digger.integrations.soundcloud.login import login
from crate_digger.integrations.soundcloud.web_session import SIGN_IN, WebSession
from crate_digger.providers.playback import PlaybackUnavailable


class QuietLog:
    """Upstream messages can contain account tokens and signed URLs; keep them transient."""

    def debug(self, message):
        pass

    def info(self, message):
        pass

    def warning(self, message):
        pass

    def error(self, message):
        pass


class SessionRejected(PlaybackUnavailable):
    """The extractor could not validate a token; anonymous fallback is forbidden."""


class AccountSession:
    def __init__(self, config, transport=None):
        self.config = config
        self.session = WebSession(config, transport)

    def token(self, rejected: str | None = None) -> str:
        return self.session.token(rejected, self.verify_token)

    def identity(self) -> str:
        return self.session.identity()

    @contextmanager
    def extractor(self):
        token = self.token()
        for attempt in range(2):
            try:
                with self._extractor_for(token) as extractor:
                    yield extractor
                    return
            except SessionRejected:
                if attempt:
                    self.session.reject(token)
                    raise
                try:
                    token = self.token(rejected=token)
                except PlaybackUnavailable:
                    self.session.reject(token)
                    raise PlaybackUnavailable(
                        "SoundCloud rejected the account session. " + SIGN_IN
                    ) from None

    @contextmanager
    def _extractor_for(self, token: str):
        from yt_dlp import YoutubeDL
        from yt_dlp.extractor.soundcloud import SoundcloudIE

        try:
            with YoutubeDL(
                {
                    "quiet": True,
                    "no_warnings": True,
                    "logger": QuietLog(),
                    "skip_download": True,
                    "cachedir": str(self.config.session_path.parent / "soundcloud-web-cache"),
                    "socket_timeout": self.config.timeout_seconds,
                    "extractor_retries": 0,
                    "retries": 0,
                    "username": "oauth",
                    "password": token,
                    "extractor_args": {"soundcloud": {"formats": ["hls_aac"]}},
                }
            ) as downloader:
                extractor = SoundcloudIE(downloader)
                # yt-dlp's default headers live on the class. Isolate each account/request.
                extractor._HEADERS = {}
                extractor.initialize()
                if extractor._HEADERS.get("Authorization") != f"OAuth {token}":
                    raise SessionRejected("SoundCloud rejected the account session. " + SIGN_IN)
                yield extractor
        except PlaybackUnavailable:
            raise
        except Exception:
            raise PlaybackUnavailable(
                "SoundCloud account access is unavailable. Try signing in again "
                "or retry later. The unofficial web connection may have changed."
            ) from None

    def verify_token(self, token: str) -> None:
        with self._extractor_for(token):
            pass

    def discover_client_id(self) -> str:
        """Read the public web identifier; never execute downloaded frontend scripts."""
        from yt_dlp import YoutubeDL
        from yt_dlp.extractor.soundcloud import SoundcloudIE

        try:
            with YoutubeDL(
                {
                    "quiet": True,
                    "no_warnings": True,
                    "logger": QuietLog(),
                    "cachedir": str(self.config.session_path.parent / "soundcloud-web-cache"),
                    "socket_timeout": self.config.timeout_seconds,
                    "extractor_retries": 0,
                }
            ) as downloader:
                extractor = SoundcloudIE(downloader)
                extractor._HEADERS = {}
                # New sign-ins must not be stranded by a rotated cached web client ID.
                extractor._update_client_id()
                client_id = extractor._CLIENT_ID
                if (
                    not isinstance(client_id, str)
                    or not client_id.isascii()
                    or not client_id.isalnum()
                ):
                    raise ValueError
                return client_id
        except Exception:
            raise PlaybackUnavailable(
                "SoundCloud browser sign-in could not be prepared. Try again later."
            ) from None

    def login(self, notify) -> dict:
        return login(self.session, self.discover_client_id(), notify, self.verify_token)

    def check(self) -> str:
        with self.extractor() as extractor:
            if not self.session.saved():
                self.session.save_login(
                    {"access_token": extractor._HEADERS["Authorization"].removeprefix("OAuth ")},
                    getattr(extractor, "_CLIENT_ID", ""),
                )
        return (
            "SoundCloud account session verified with SoundCloud. "
            "Uses the unofficial web connection; full playback availability is checked per track."
        )

    def stream(self, external_id: str) -> tuple[str, dict[str, str]]:
        with self.extractor() as extractor:
            info = extractor.extract(f"https://api-v2.soundcloud.com/tracks/{external_id}")
        if not isinstance(info, dict) or str(info.get("id")) != external_id:
            raise PlaybackUnavailable("SoundCloud returned a different track identity.")
        formats = [
            item
            for item in info.get("formats", [])
            if item.get("protocol") == "m3u8_native"
            and item.get("format_id", "").startswith("hls_aac")
            and "preview" not in item.get("format_id", "").lower()
        ]
        if not formats:
            raise PlaybackUnavailable(
                "SoundCloud did not offer a full supported stream to this account. "
                "Open its SoundCloud link or try another source."
            )
        selected = max(formats, key=lambda item: item.get("abr") or 0)
        uploader = info.get("uploader")
        if not isinstance(uploader, str) or not uploader.strip():
            raise PlaybackUnavailable("SoundCloud did not identify this track's uploader.")
        attribution = {"uploader": uploader}
        profile = info.get("uploader_url")
        if isinstance(profile, str):
            parsed = urlsplit(profile)
            if parsed.scheme == "https" and parsed.netloc == "soundcloud.com":
                attribution["uploader_url"] = profile
        return selected["url"], attribution
