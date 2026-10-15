"""Launching a Playwright browser, shared by integrations that read web pages."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Literal, cast

from crate_digger.plugins import ConfigModel

if TYPE_CHECKING:
    from playwright.sync_api import Browser, BrowserContext, Playwright


class BrowserConfig(ConfigModel):
    browser: Literal["chromium", "firefox", "webkit"] = "chromium"
    headless: bool = True
    slow_mo_ms: int = 0


def launch(
    playwright: Playwright, config: BrowserConfig, user_data_dir: Path | None, user_agent: str
) -> Browser | BrowserContext:
    """A persistent context when there is a profile directory, else a fresh browser."""
    browser_type = getattr(playwright, config.browser)
    if user_data_dir:
        user_data_dir.mkdir(parents=True, exist_ok=True)
        return cast(
            "Browser | BrowserContext",
            browser_type.launch_persistent_context(
                str(user_data_dir),
                headless=config.headless,
                slow_mo=config.slow_mo_ms,
                user_agent=user_agent,
            ),
        )
    return cast(
        "Browser | BrowserContext",
        browser_type.launch(headless=config.headless, slow_mo=config.slow_mo_ms),
    )
