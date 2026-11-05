"""Vendor-independent acquisition capabilities."""

from crate_digger.plugins import Plugin


class Downloader(Plugin):
    kind = "downloader"
    providers: tuple[str, ...] = ()
    uses_provider_session: bool = False

    def check_session(self, session: dict[str, str]) -> str:
        """Verify the runtime with provider-owned credentials, without downloading media."""
        raise NotImplementedError


class Importer(Plugin):
    kind = "importer"
