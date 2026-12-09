"""Taux EUR→CHF du jour (API gratuite Frankfurter/BCE), mis en cache 24 h en base."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta

import httpx
from sqlmodel import Session

from . import settings_store as st
from .models import utcnow

log = logging.getLogger("veille.fx")
URLS = (
    "https://api.frankfurter.app/latest?from=EUR&to=CHF",
    "https://api.frankfurter.dev/v1/latest?base=EUR&symbols=CHF",
)
CACHE_TTL = timedelta(hours=24)


async def eur_to_chf(session: Session, client: httpx.AsyncClient | None = None) -> float:
    """Taux en cache si < 24 h, sinon rafraîchi ; en cas d'échec réseau on réutilise l'ancien taux."""
    cached = st.get_float(session, "fx_eur_chf", 0.0)
    updated = st.get(session, "fx_updated_at")
    if cached > 0 and updated:
        try:
            if utcnow() - datetime.fromisoformat(updated) < CACHE_TTL:
                return cached
        except ValueError:
            pass
    own = client is None
    client = client or httpx.AsyncClient(timeout=10, follow_redirects=True)
    try:
        for url in URLS:
            try:
                r = await client.get(url)
                r.raise_for_status()
                rate = float(r.json()["rates"]["CHF"])
                st.set_(session, "fx_eur_chf", str(rate))
                st.set_(session, "fx_updated_at", utcnow().isoformat())
                return rate
            except (httpx.HTTPError, KeyError, ValueError) as e:
                log.warning("taux de change indisponible via %s : %s", url, e)
    finally:
        if own:
            await client.aclose()
    if cached > 0:
        return cached
    raise RuntimeError("Taux EUR→CHF indisponible (réseau) et aucun taux en cache")
