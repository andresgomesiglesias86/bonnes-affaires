"""Repli Playwright (Chromium headless) pour les pages dont les prix sont chargés en JavaScript."""
from __future__ import annotations

import asyncio
import logging
import os

from .base import ScraperError
from .http import HEADERS, USER_AGENTS

log = logging.getLogger("veille.browser")
_sem = asyncio.Semaphore(1)  # un seul Chromium à la fois (économe sur un Raspberry Pi)


def available() -> bool:
    try:
        import playwright  # noqa: F401
        return True
    except ImportError:
        return False


async def render(url: str, timeout_ms: int = 30000) -> str:
    """Retourne le HTML rendu après exécution du JavaScript."""
    try:
        from playwright.async_api import async_playwright
    except ImportError as e:
        raise ScraperError("Playwright n'est pas installé") from e
    async with _sem:
        try:
            async with async_playwright() as pw:
                browser = await pw.chromium.launch(args=["--no-sandbox"], executable_path=os.getenv("CHROMIUM_PATH") or None)
                try:
                    ctx = await browser.new_context(user_agent=USER_AGENTS[0], locale="fr-CH",
                                                    timezone_id="Europe/Zurich",
                                                    extra_http_headers={"Accept-Language": HEADERS["Accept-Language"]})
                    page = await ctx.new_page()
                    await page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
                    try:
                        await page.wait_for_load_state("networkidle", timeout=10000)
                    except Exception:  # noqa: BLE001 - certains sites n'atteignent jamais networkidle
                        pass
                    await page.wait_for_timeout(1500)
                    return await page.content()
                finally:
                    await browser.close()
        except ScraperError:
            raise
        except Exception as e:  # noqa: BLE001
            raise ScraperError(f"Playwright : {type(e).__name__}: {str(e)[:200]}") from e
