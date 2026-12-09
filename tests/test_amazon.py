from types import SimpleNamespace as NS

import pytest

from scrapers import amazon
from scrapers.amazon import AmazonRateLimited, AmazonSource, item_to_product


def item(amount=449.0, currency="EUR", avail="IN_STOCK", cond="New", asin="B0TEST", buybox=True, title="Sony PlayStation 5 Slim"):
    listing = NS(price=NS(money=NS(amount=amount, currency=currency)), availability=NS(type=avail),
                 condition=NS(value=cond), is_buy_box_winner=buybox)
    return NS(asin=asin, detail_page_url=f"https://www.amazon.de/dp/{asin}?tag=moi-21",
              item_info=NS(title=NS(display_value=title)),
              images=NS(primary=NS(large=NS(url="https://m.media-amazon.com/x.jpg"), medium=None, small=None)),
              offers_v2=NS(listings=[listing]))


def test_conversion_margin_and_affiliate_link():
    p = item_to_product(item(), "amazon.de", eur_chf=0.93, margin_pct=10)
    assert p.price == pytest.approx(449 * 0.93 * 1.10, abs=0.01)
    assert (p.orig_price, p.orig_currency, p.orig_label) == (449.0, "EUR", "amazon.de")
    assert "tag=moi-21" in p.url  # lien d'affiliation conservé tel que renvoyé par l'API
    assert p.canonical == "amazon.de:B0TEST" and p.image.endswith("x.jpg")


@pytest.mark.parametrize("it", [item(avail="OUT_OF_STOCK"), item(cond="Used"), item(currency="USD"), item(amount=0)])
def test_rejected_items(it):
    assert item_to_product(it, "amazon.de", 0.93, 0) is None


def test_no_offers():
    it = item()
    it.offers_v2 = NS(listings=[])
    assert item_to_product(it, "amazon.de", 0.93, 0) is None


def test_missing_credentials(monkeypatch):
    monkeypatch.setattr(amazon.config, "AMAZON_CREDENTIAL_ID", "")
    assert not amazon.is_configured() and "AMAZON_CREDENTIAL_ID" in amazon.missing_credentials()


async def test_search_stops_on_429(monkeypatch):
    src = AmazonSource(0.93, 0, ["amazon.de", "amazon.fr"])
    calls = []

    def fake(mp, kw, n):
        calls.append(mp)
        raise AmazonRateLimited("429")
    monkeypatch.setattr(src, "_search_sync", fake)
    with pytest.raises(AmazonRateLimited):
        await src.search("ps5")
    assert calls == ["amazon.de"]  # pas d'insistance, pas de marketplace suivant


async def test_search_collects_both_marketplaces(monkeypatch):
    src = AmazonSource(0.9, 0, ["amazon.de", "amazon.fr"])
    monkeypatch.setattr(src, "_search_sync", lambda mp, kw, n: [item(asin="B0" + mp[-2:].upper())])
    ps = await src.search("ps5")
    assert [p.canonical for p in ps] == ["amazon.de:B0DE", "amazon.fr:B0FR"]


def test_with_real_sdk_models():
    """Désérialise une réponse au format Creators API avec les vrais modèles du SDK."""
    from creatorsapi_python_sdk.models.item import Item

    it = Item.from_dict({
        "asin": "B0REAL", "detailPageURL": "https://www.amazon.fr/dp/B0REAL?tag=x-21",
        "itemInfo": {"title": {"displayValue": "Console PS5", "label": "Title", "locale": "fr_FR"}},
        "images": {"primary": {"large": {"url": "https://m.media-amazon.com/l.jpg", "height": 500, "width": 500}}},
        "offersV2": {"listings": [{
            "availability": {"type": "IN_STOCK", "message": "En stock"}, "condition": {"value": "New"},
            "isBuyBoxWinner": True,
            "price": {"money": {"amount": 479.0, "currency": "EUR", "displayAmount": "479,00 €"}}}]}})
    p = item_to_product(it, "amazon.fr", 0.9259, 0)
    assert p is not None and p.price == pytest.approx(443.5, abs=0.1) and p.orig_price == 479.0
    assert p.url.endswith("tag=x-21") and p.image.endswith("l.jpg")
