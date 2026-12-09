"""Briques d'extraction partagées : prix suisses, JSON-LD, JSON embarqué, cartes HTML."""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Iterator
from urllib.parse import urljoin
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup, Tag

from .base import Product

ZURICH = ZoneInfo("Europe/Zurich")

# ---------------------------------------------------------------- prix
_NUM = r"\d{1,3}(?:[’'’   ]\d{3})+|\d+"
_DASH = r"[–—\-]+"
PRICE_RE = re.compile(
    rf"(?:(?:CHF|SFr\.?|Fr\.)\s*(?P<a>{_NUM})(?:[.,](?P<ad>\d{{1,2}}|{_DASH}))?)"
    rf"|(?:(?<![\d.,/:])(?P<b>{_NUM})[.,](?P<bd>\d{{2}}|{_DASH})(?![\d]|\.\d))"
    rf"|(?:(?<![\d.,/:])(?P<c>{_NUM})\s*(?:CHF|SFr\.?|Fr\.)(?![A-Za-z]))",
    re.I,
)


def _to_float(whole: str, dec: str | None) -> float:
    n = float(re.sub(r"\D", "", whole))
    if dec and dec.isdigit():
        n += int(dec) / (10 ** len(dec))
    return n


def find_prices(text: str) -> list[float]:
    out = []
    for m in PRICE_RE.finditer(text or ""):
        if m.group("a"):
            out.append(_to_float(m.group("a"), m.group("ad")))
        elif m.group("b"):
            out.append(_to_float(m.group("b"), m.group("bd")))
        else:
            out.append(_to_float(m.group("c"), None))
    return out


def parse_price(value: Any) -> float | None:
    """'CHF 1'299.–', 449, '449.90', {'amount': 449} -> float."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value) if value > 0 else None
    if isinstance(value, dict):
        for k in ("amountInclusive", "amount", "value", "current", "price", "currentPrice", "amountIncl"):
            if k in value:
                p = parse_price(value[k])
                if p:
                    return p
        return None
    if isinstance(value, str):
        s = value.strip()
        if re.fullmatch(r"\d+(\.\d+)?", s):
            return float(s) if float(s) > 0 else None
        prices = find_prices(s)
        return prices[0] if prices else None
    return None


# ---------------------------------------------------------------- JSON embarqué
def iter_json_ld(soup: BeautifulSoup) -> Iterator[dict]:
    for tag in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(tag.string or tag.get_text() or "")
        except (ValueError, TypeError):
            continue
        yield from walk_dicts(data)


def walk_dicts(obj: Any) -> Iterator[dict]:
    if isinstance(obj, dict):
        yield obj
        for v in obj.values():
            yield from walk_dicts(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from walk_dicts(v)


def embedded_json(soup: BeautifulSoup) -> list[Any]:
    """__NEXT_DATA__, __NUXT__, window.__*STATE__ = {...} et scripts application/json."""
    found: list[Any] = []
    for tag in soup.find_all("script"):
        txt = tag.string or tag.get_text() or ""
        if not txt.strip():
            continue
        if tag.get("id") == "__NEXT_DATA__" or tag.get("type") == "application/json":
            try:
                found.append(json.loads(txt))
            except ValueError:
                pass
            continue
        m = re.search(r"window\.__[A-Z_]*(?:STATE|DATA)__\s*=\s*(\{.*\})\s*;?\s*$", txt, re.S)
        if m:
            try:
                found.append(json.loads(m.group(1)))
            except ValueError:
                pass
    return found


def _is_type(d: dict, name: str) -> bool:
    t = d.get("@type")
    return t == name or (isinstance(t, list) and name in t)


def _first_image(v: Any) -> str | None:
    if isinstance(v, list):
        v = v[0] if v else None
    if isinstance(v, dict):
        v = v.get("url") or v.get("contentUrl")
    return v if isinstance(v, str) else None


def products_from_json_ld(soup: BeautifulSoup, base_url: str) -> list[Product]:
    out, seen = [], set()
    for d in iter_json_ld(soup):
        if not _is_type(d, "Product"):
            continue
        offers = d.get("offers")
        if isinstance(offers, list):
            offers = offers[0] if offers else {}
        offers = offers or {}
        if isinstance(offers, dict) and offers.get("@type") == "AggregateOffer":
            price = parse_price(offers.get("lowPrice") or offers.get("price"))
        else:
            price = parse_price(offers.get("price"))
        cur = (offers.get("priceCurrency") or "CHF").upper()
        url = d.get("url") or offers.get("url")
        title = d.get("name")
        if not (title and url and price) or cur != "CHF":
            continue
        url = urljoin(base_url, url)
        if url in seen:
            continue
        seen.add(url)
        avail = str(offers.get("availability", "")).lower()
        out.append(Product(title=str(title).strip(), price=price, url=url, image=_first_image(d.get("image")),
                           available=not any(x in avail for x in ("outofstock", "soldout", "discontinued"))))
    return out


_TITLE_KEYS = ("title", "name", "productName", "designation", "label")
_URL_KEYS = ("url", "href", "link", "productUrl", "canonicalUrl", "relativeUrl", "path")
_PRICE_KEYS = ("price", "currentPrice", "salesPrice", "priceValue", "amountInclusive", "buyNowPrice")
_IMG_KEYS = ("image", "imageUrl", "thumbnail", "imageSrc", "img", "preview")


def _pick(d: dict, keys: tuple[str, ...]):
    for k in keys:
        if k in d and d[k] not in (None, "", [], {}):
            return d[k]
    return None


def products_from_json(blobs: list[Any], base_url: str, url_builder=None, price_keys=_PRICE_KEYS) -> list[Product]:
    """Cherche récursivement des objets « produit » (titre + prix + URL) dans du JSON embarqué."""
    out, seen = [], set()
    for blob in blobs:
        for d in walk_dicts(blob):
            title = _pick(d, _TITLE_KEYS)
            price = parse_price(_pick(d, price_keys))
            url = _pick(d, _URL_KEYS)
            if url_builder and not isinstance(url, str):
                url = url_builder(d)
            if not (isinstance(title, str) and price and isinstance(url, str)):
                continue
            if not (url.startswith("/") or url.startswith("http")) or len(title) < 3:
                continue
            url = urljoin(base_url, url)
            if url in seen:
                continue
            seen.add(url)
            img = _pick(d, _IMG_KEYS)
            out.append(Product(title=title.strip(), price=price, url=url, image=_first_image(img)))
    return out


# ---------------------------------------------------------------- cartes HTML
_OLD_PRICE_CLASS = re.compile(r"old|strike|was|crossed|line-through|original|rrp|uvp|statt|before|instead", re.I)


def _link_key(href: str) -> str:
    return re.sub(r"[?#].*$", "", href).rstrip("/")


def _clean_price_text(card: Tag) -> str:
    """Texte de la carte sans les prix barrés / anciens prix."""
    clone = BeautifulSoup(str(card), "lxml")
    for t in clone.find_all(["del", "s", "strike"]):
        t.decompose()
    for t in clone.find_all(class_=_OLD_PRICE_CLASS):
        t.decompose()
    for t in clone.find_all(["script", "style"]):
        t.decompose()
    return clone.get_text(" ", strip=True)


def _img_url(card: Tag, base_url: str) -> str | None:
    img = card.find("img")
    if not img:
        return None
    src = img.get("src") or img.get("data-src") or img.get("data-lazy-src")
    if (not src or src.startswith("data:")) and (img.get("srcset") or img.get("data-srcset")):
        src = (img.get("srcset") or img.get("data-srcset")).split(",")[0].strip().split(" ")[0]
    return urljoin(base_url, src) if src and not src.startswith("data:") else None


def _title_of(card: Tag, anchor: Tag) -> str:
    for sel in ("h1", "h2", "h3", "h4"):
        h = card.find(sel)
        if h and h.get_text(strip=True):
            return h.get_text(" ", strip=True)
    for a in card.find_all("a", href=True):
        if a.get("href") == anchor.get("href"):
            t = a.get("title") or a.get("aria-label") or a.get_text(" ", strip=True)
            if t and len(t) > 5:
                return t.strip()
    img = card.find("img")
    return (img.get("alt") or "").strip() if img else ""


def products_from_cards(soup: BeautifulSoup, base_url: str, link_re: str, postprocess=None) -> list[Product]:
    """Détecte les cartes produit à partir des liens correspondant à `link_re`.

    Pour chaque lien, on remonte jusqu'au plus grand ancêtre qui ne contient qu'un seul produit :
    c'est la « carte ». Le prix est le premier prix non barré de la carte.
    """
    rx = re.compile(link_re)
    anchors = [a for a in soup.find_all("a", href=True) if rx.search(a["href"])]
    out, seen = [], set()
    for a in anchors:
        key = _link_key(urljoin(base_url, a["href"]))
        if key in seen:
            continue
        node = a
        while node.parent is not None and node.parent.name not in ("body", "html", "[document]"):
            keys = {_link_key(urljoin(base_url, x["href"])) for x in node.parent.find_all("a", href=True) if rx.search(x["href"])}
            if len(keys) > 1:
                break
            node = node.parent
        seen.add(key)
        text = _clean_price_text(node)
        prices = find_prices(text)
        title = _title_of(node, a)
        if not prices or not title:
            continue
        p = Product(title=title, price=prices[0], url=urljoin(base_url, a["href"]).split("#")[0],
                    image=_img_url(node, base_url), available="indisponible" not in text.lower() and "épuisé" not in text.lower())
        if postprocess:
            postprocess(p, text, node)
        out.append(p)
    return out


# ---------------------------------------------------------------- dates (enchères)
_DATE_RE = re.compile(r"(\d{1,2})[./](\d{1,2})(?:[./](\d{2,4}))?\.?[\sà,]*?(\d{1,2})[:h](\d{2})")


def parse_end_date(text: str, now: datetime | None = None) -> datetime | None:
    """« 12.12.2026 18:30 » / « 12.12. à 18h30 » -> datetime UTC naïf."""
    m = _DATE_RE.search(text or "")
    if not m:
        return None
    d, mo, y, h, mi = m.groups()
    now_local = (now or datetime.now(timezone.utc)).astimezone(ZURICH)
    year = int(y) + 2000 if y and len(y) == 2 else int(y) if y else now_local.year
    try:
        dt = datetime(year, int(mo), int(d), int(h), int(mi), tzinfo=ZURICH)
    except ValueError:
        return None
    if not y and dt < now_local - timedelta(days=1):
        dt = dt.replace(year=year + 1)
    return dt.astimezone(timezone.utc).replace(tzinfo=None)
