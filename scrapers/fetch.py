"""Récupère et parse une page de recherche : HTTP d'abord, Playwright si la page brute est vide."""
from __future__ import annotations

import logging

from app import config

from . import browser
from .base import BaseScraper, BlockedError, Product
from .http import SiteSession, looks_blocked

log = logging.getLogger("veille.fetch")


async def fetch_products(scraper: BaseScraper, session: SiteSession, url: str, *, allow_browser: bool | None = None) -> list[Product]:
    allow_browser = config.USE_BROWSER_FALLBACK if allow_browser is None else allow_browser
    html = await session.get(url)
    products = scraper.parse(html, url)
    if products:
        return products
    if looks_blocked(html):
        raise BlockedError("captcha / page de protection anti-robot détecté(e)")
    if scraper.is_empty_result(html):
        return []
    if allow_browser and browser.available():
        log.info("%s : aucun produit dans le HTML brut, repli Playwright", session.name)
        rendered = await browser.render(url)
        products = scraper.parse(rendered, url)
        if not products and looks_blocked(rendered):
            raise BlockedError("captcha / page de protection anti-robot détecté(e) (navigateur)")
        return products
    return []
