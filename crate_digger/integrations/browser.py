"""Launching a Playwright browser, shared by integrations that read web pages."""

from __future__ import annotations

import json
import os
from pathlib import Path
from platform import system
from tempfile import NamedTemporaryFile, TemporaryDirectory
from typing import TYPE_CHECKING, Any, Literal

from crate_digger.plugins import ConfigModel

if TYPE_CHECKING:
    from playwright.sync_api import Browser, BrowserContext, Playwright


class BrowserConfig(ConfigModel):
    browser: Literal["camoufox"] = "camoufox"
    headless: bool = True
    slow_mo_ms: int = 0


def launch(
    playwright: Playwright, config: BrowserConfig, user_data_dir: Path | None
) -> Browser | BrowserContext:
    """A persistent context when there is a profile directory, else a fresh browser."""
    from camoufox import NewBrowser

    options: dict[str, Any] = {
        "headless": config.headless,
        "slow_mo": config.slow_mo_ms,
        "enable_cache": True,
        "os": {"Darwin": "macos", "Linux": "linux", "Windows": "windows"}[system()],
    }
    if config.headless and system() == "Darwin":
        # Camoufox's select_option events can open a dropdown even when headless.
        # Keep those menus inside the browser rather than on the Mac desktop.
        options["firefox_user_prefs"] = {"widget.macos.allow-native-select": False}
    if user_data_dir:
        # Keep the former Chromium profile intact when upgrading an installation.
        profile = user_data_dir / "camoufox"
        profile.mkdir(parents=True, exist_ok=True)
        options.update(
            persistent_context=True,
            user_data_dir=str(profile),
            fingerprint_preset=_profile_preset(profile, options["os"]),
        )
    return NewBrowser(playwright, **options)


def _profile_preset(profile: Path, native_os: str) -> dict:
    """Keep a saved session's device identity stable without persisting environment secrets."""
    from camoufox.fingerprints import get_random_preset
    from camoufox.pkgman import installed_verstr

    path = profile / "identity.json"
    if path.exists():
        saved = json.loads(path.read_text())
        if saved.get("os") != native_os or not isinstance(saved.get("preset"), dict):
            raise ValueError(f"Browser identity in {path} does not match this host")
        return saved["preset"]
    preset = get_random_preset(os=native_os, ff_version=installed_verstr())
    if not preset:
        raise ValueError(f"Camoufox has no device preset for {native_os}")
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", dir=profile, encoding="utf-8", delete=False) as file:
            temporary = Path(file.name)
            json.dump({"os": native_os, "preset": preset}, file)
        os.replace(temporary, path)
    finally:
        if temporary:
            temporary.unlink(missing_ok=True)
    return preset


if __name__ == "__main__":
    # Bake the fingerprint model into the image while its Python environment is writable.
    with TemporaryDirectory() as directory:
        _profile_preset(
            Path(directory), {"Darwin": "macos", "Linux": "linux", "Windows": "windows"}[system()]
        )
