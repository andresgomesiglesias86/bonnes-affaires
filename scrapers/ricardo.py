"""Ricardo : annonces « Achat immédiat » et « Enchère » (prix actuel + date de fin)."""
from __future__ import annotations

from datetime import datetime, timezone
from urllib.parse import urljoin, urlsplit

from .base import Product
from .common import (_IMG_KEYS, _first_image, _pick, embedded_json, parse_end_date, parse_price,
                     products_from_cards, products_from_json_ld, walk_dicts)
from .generic import CascadeScraper

AUCTION_WORDS = ("enchère", "offre actuelle", "offres", "gebot", "auktion")
_PRICE_FIELDS = ("buyNowPrice", "bidPrice", "currentBid", "startPrice", "price")


def _parse_iso(value) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return (dt.astimezone(timezone.utc) if dt.tzinfo else dt).replace(tzinfo=None)


def listing_from_json(d: dict) -> tuple[str, float | None, datetime | None]:
    """(kind, prix en CHF, fin) d'après un objet d'annonce Ricardo.

    Enchère : prix = offre actuelle (ou prix de départ), avec date de fin.
    Achat immédiat : prix = prix d'achat.
    """
    buy_now = parse_price(d.get("buyNowPrice"))
    bid = parse_price(d.get("bidPrice") or d.get("currentBid") or d.get("startPrice"))
    if d.get("isAuction") is True or d.get("hasBids") is True or (bid and not buy_now):
        return "auction", bid or buy_now, _parse_iso(d.get("endDate") or d.get("closingTime") or d.get("endsAt"))
    return "buy_now", buy_now or parse_price(d.get("price")), None


class RicardoScraper(CascadeScraper):
    parser_name = "ricardo"
    link_re = r"/(?:[a-z]{2}/)?a/[^?#]*?\d{6,}"

    def url_builder(self, d: dict) -> str | None:
        ident = d.get("id") or d.get("articleId")
        return f"/fr/a/{ident}/" if ident and str(ident).isdigit() else None

    def products_from_state(self, blobs, base: str) -> list[Product]:
        out, seen = [], set()
        for blob in blobs:
            for d in walk_dicts(blob):
                title = d.get("title") or d.get("name")
                if not isinstance(title, str) or not any(k in d for k in _PRICE_FIELDS):
                    continue
                url = d.get("url") or d.get("href") or self.url_builder(d)
                if not isinstance(url, str):
                    continue
                kind, price, end = listing_from_json(d)
                full = urljoin(base, url)
                if not price or full in seen:
                    continue
                seen.add(full)
                out.append(Product(title=title.strip(), price=price, url=full,
                                   image=_first_image(_pick(d, _IMG_KEYS)), kind=kind, end_date=end))
        return out

    def postprocess(self, p: Product, text: str, node) -> None:
        low = text.lower()
        if any(w in low for w in AUCTION_WORDS) and "achat immédiat" not in low:
            p.kind = "auction"
            p.end_date = parse_end_date(text)

    def parse(self, html: str, url: str) -> list[Product]:
        parts = urlsplit(url)
        base = f"{parts.scheme}://{parts.netloc}"
        soup = self.soup(html)
        return (self.products_from_state(embedded_json(soup), base)
                or products_from_json_ld(soup, base)
                or products_from_cards(soup, base, self.link_re, self.postprocess))
