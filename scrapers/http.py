"""Client HTTP « poli » : User-Agent réaliste, délai 2–5 s par site, retry limité, détection de blocage."""
from __future__ import annotations

import asyncio
import logging
import random
import time

import httpx

from .base import BlockedError, ScraperError

log = logging.getLogger("veille.http")

DELAY_RANGE = (2.0, 5.0)  # secondes entre deux requêtes sur le même site
TIMEOUT = 25.0
ATTEMPTS = 2  # « 2 essais max »

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4 Safari/605.1.15",
    "Mozilla/5.0 (X11; Linux x86_64; rv:125.0) Gecko/20100101 Firefox/125.0",
]
HEADERS = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "fr-CH,fr;q=0.9,de-CH;q=0.7,en;q=0.5",
}
BLOCK_MARKERS = ("captcha", "access denied", "are you a robot", "verify you are human", "unusual traffic",
                 "accès refusé", "pardon our interruption", "cf-challenge", "robot check")


def looks_blocked(html: str) -> bool:
    low = html[:60000].lower()
    return any(m in low for m in BLOCK_MARKERS)


class SiteSession:
    """Une session par site et par scan : requêtes strictement séquentielles + délai aléatoire."""

    def __init__(self, name: str, client: httpx.AsyncClient | None = None):
        self.name = name
        self._own = client is None
        self.client = client or httpx.AsyncClient(
            follow_redirects=True, timeout=TIMEOUT, http2=False,
            headers={**HEADERS, "User-Agent": random.choice(USER_AGENTS)})
        self._last = 0.0
        self._lock = asyncio.Lock()

    async def _pause(self) -> None:
        lo, hi = DELAY_RANGE
        if self._last and hi > 0:
            wait = random.uniform(lo, hi) - (time.monotonic() - self._last)
            if wait > 0:
                await asyncio.sleep(wait)

    async def get(self, url: str) -> str:
        async with self._lock:
            last_exc: Exception | None = None
            for attempt in range(1, ATTEMPTS + 1):
                await self._pause()
                try:
                    r = await self.client.get(url)
                    self._last = time.monotonic()
                except (httpx.TimeoutException, httpx.TransportError) as e:
                    self._last = time.monotonic()
                    last_exc = e
                    log.warning("%s: %s (essai %d/%d)", self.name, type(e).__name__, attempt, ATTEMPTS)
                    continue
                if r.status_code in (401, 403, 429):
                    raise BlockedError(f"HTTP {r.status_code} (accès refusé / limite de requêtes)")
                if r.status_code >= 500:
                    last_exc = ScraperError(f"HTTP {r.status_code}")
                    continue
                if r.status_code >= 400:
                    raise ScraperError(f"HTTP {r.status_code}")
                return r.text
            raise ScraperError(f"échec après {ATTEMPTS} essais : {last_exc}")

    async def aclose(self) -> None:
        if self._own:
            await self.client.aclose()
