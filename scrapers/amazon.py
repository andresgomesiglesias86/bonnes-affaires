"""Amazon via l'API officielle Creators API (aucun scraping).

Recherche par mots-clés (SearchItems) avec les offres OffersV2 pour le prix et la disponibilité.
Les prix EUR sont convertis en CHF (+ marge d'import) ; les liens sont les liens d'affiliation renvoyés par l'API.
"""
from __future__ import annotations

import asyncio
import logging

from app import config

from .base import Product, ScraperError

log = logging.getLogger("veille.amazon")


class AmazonRateLimited(ScraperError):
    """429 : on journalise et on réessaie au scan suivant (pas de boucle)."""


def missing_credentials() -> list[str]:
    names = {
        "AMAZON_CREDENTIAL_ID": config.AMAZON_CREDENTIAL_ID,
        "AMAZON_CREDENTIAL_SECRET": config.AMAZON_CREDENTIAL_SECRET,
        "AMAZON_PARTNER_TAG": config.AMAZON_PARTNER_TAG,
    }
    return [k for k, v in names.items() if not v.strip()]


def is_configured() -> bool:
    return not missing_credentials()


def _pick_listing(item):
    listings = (item.offers_v2.listings if item.offers_v2 and item.offers_v2.listings else [])
    new = [l for l in listings if not (l.condition and l.condition.value and l.condition.value.lower() not in ("new", "neuf"))]
    for l in new:  # l'offre gagnante (Buy Box) d'abord
        if l.is_buy_box_winner and l.price and l.price.money and l.price.money.amount:
            return l
    return next((l for l in new if l.price and l.price.money and l.price.money.amount), None)


def item_to_product(item, marketplace: str, eur_chf: float, margin_pct: float) -> Product | None:
    """Convertit un Item de l'API en Product normalisé (prix CHF = prix EUR × taux × (1 + marge))."""
    listing = _pick_listing(item)
    if listing is None or not item.detail_page_url or not item.asin:
        return None
    availability = (listing.availability.type or "").upper() if listing.availability else ""
    if "OUT" in availability:
        return None
    money = listing.price.money
    if (money.currency or "EUR").upper() != "EUR":
        return None
    title = item.item_info.title.display_value if item.item_info and item.item_info.title else None
    if not title:
        return None
    img = None
    if item.images and item.images.primary:
        for size in ("large", "medium", "small"):
            s = getattr(item.images.primary, size, None)
            if s and s.url:
                img = s.url
                break
    eur = float(money.amount)
    chf = round(eur * eur_chf * (1 + margin_pct / 100.0), 2)
    return Product(title=title, price=chf, url=item.detail_page_url, image=img, available=True,
                   orig_price=eur, orig_currency="EUR", orig_label=marketplace, canonical=f"{marketplace}:{item.asin}")


class AmazonSource:
    def __init__(self, eur_chf: float, margin_pct: float = 0.0, marketplaces: list[str] | None = None):
        self.eur_chf = eur_chf
        self.margin_pct = margin_pct
        self.marketplaces = marketplaces or config.AMAZON_MARKETPLACES

    def _client(self, marketplace: str):
        from amazon_creatorsapi import AmazonCreatorsApi

        return AmazonCreatorsApi(
            credential_id=config.AMAZON_CREDENTIAL_ID, credential_secret=config.AMAZON_CREDENTIAL_SECRET,
            version=config.AMAZON_API_VERSION, tag=config.AMAZON_PARTNER_TAG,
            marketplace=f"www.{marketplace}", throttling=1.0, retries=0)  # retries=0 : jamais de boucle sur 429

    def _search_sync(self, marketplace: str, keyword: str, count: int) -> list:
        from amazon_creatorsapi.errors import ItemsNotFoundError, TooManyRequestsError
        from creatorsapi_python_sdk.models.search_items_resource import SearchItemsResource as R

        resources = [R.ITEM_INFO_DOT_TITLE, R.IMAGES_DOT_PRIMARY_DOT_LARGE, R.OFFERS_V2_DOT_LISTINGS_DOT_PRICE,
                     R.OFFERS_V2_DOT_LISTINGS_DOT_AVAILABILITY, R.OFFERS_V2_DOT_LISTINGS_DOT_CONDITION,
                     R.OFFERS_V2_DOT_LISTINGS_DOT_IS_BUY_BOX_WINNER]
        try:
            res = self._client(marketplace).search_items(keywords=keyword, item_count=count, resources=resources)
        except ItemsNotFoundError:
            return []
        except TooManyRequestsError as e:
            raise AmazonRateLimited(f"{marketplace} : quota dépassé (429), nouvel essai au prochain scan") from e
        return list(res.items or [])

    async def search(self, keyword: str, count: int = 10) -> list[Product]:
        """Une requête par marketplace. Sur 429, on s'arrête immédiatement (AmazonRateLimited)."""
        out: list[Product] = []
        for mp in self.marketplaces:
            try:
                items = await asyncio.to_thread(self._search_sync, mp, keyword, count)
            except AmazonRateLimited:
                raise
            except ScraperError:
                raise
            except Exception as e:  # noqa: BLE001 - erreurs d'auth, réseau, accès refusé…
                raise ScraperError(f"{mp} : {type(e).__name__}: {str(e)[:200]}") from e
            for it in items:
                p = item_to_product(it, mp, self.eur_chf, self.margin_pct)
                if p:
                    out.append(p)
        return out
