from datetime import datetime
from pathlib import Path

import pytest

from scrapers import PARSERS
from scrapers.base import build_search_url
from scrapers.common import find_prices, parse_end_date, parse_price

FIX = Path(__file__).parent / "fixtures"


def load(name):
    return (FIX / name).read_text(encoding="utf-8")


def test_prices():
    assert find_prices("CHF 1'299.–") == [1299.0]
    assert find_prices("449.–") == [449.0]
    assert find_prices("Fr. 89.90 / 12.50 CHF") == [89.9, 12.5]
    assert find_prices("Fin 08.12.2026 Mem 16 GB") == []  # dates et capacités ne sont pas des prix
    assert parse_price("1 299.00") == 1299.0 and parse_price({"amount": 5}) == 5.0 and parse_price(None) is None


def test_end_date():
    assert parse_end_date("Fin 12.12.2026 18:30") == datetime(2026, 12, 12, 17, 30)  # CET -> UTC
    assert parse_end_date("12.12. à 18h30") is not None
    assert parse_end_date("rien") is None


def test_search_url_encoding():
    assert build_search_url("https://x.ch/fr/s/{query}", "ps5 slim") == "https://x.ch/fr/s/ps5%20slim"
    assert build_search_url("https://x.ch/search?q={query}", "ps5 slim") == "https://x.ch/search?q=ps5+slim"


def test_galaxus_jsonld():
    ps = PARSERS["galaxus"]().parse(load("digitec_jsonld.html"), "https://www.digitec.ch/fr/search?q=ps5")
    assert [p.title for p in ps] == ["Sony PlayStation 5 Slim (Édition Standard, 1 To)", "Coque de protection PS5 Slim"]
    assert ps[0].price == 449.0 and ps[0].url.startswith("https://www.digitec.ch/fr/s1/product/")
    assert ps[0].available and not ps[1].available  # OutOfStock
    assert ps[0].image.endswith("ps5.jpg")


def test_galaxus_cards_skip_old_price_and_dedupe():
    ps = PARSERS["galaxus"]().parse(load("galaxus_cards.html"), "https://www.galaxus.ch/fr/search?q=ps5")
    assert len(ps) == 2  # sans prix ignoré, doublon fusionné
    assert (ps[0].title, ps[0].price) == ("Sony PlayStation 5 Digital Edition", 399.0)  # pas 599 (barré)
    assert ps[1].price == 69.9 and ps[1].image == "https://static01.galaxus.com/b.jpg"


def test_ricardo_next_data_buy_now_and_auction():
    ps = {p.url: p for p in PARSERS["ricardo"]().parse(load("ricardo_next_data.html"), "https://www.ricardo.ch/fr/s/ps5")}
    buy = ps["https://www.ricardo.ch/fr/a/1234567890/"]
    assert buy.kind == "buy_now" and buy.price == 380.0
    auc = ps["https://www.ricardo.ch/fr/a/1234567891/"]
    assert auc.kind == "auction" and auc.price == 150.0 and auc.end_date == datetime(2026, 12, 12, 17, 30)
    both = ps["https://www.ricardo.ch/fr/a/1234567892/"]
    assert both.kind == "buy_now" and both.price == 25.0


def test_ricardo_html_fallback():
    ps = PARSERS["ricardo"]().parse(load("ricardo_cards.html"), "https://www.ricardo.ch/fr/s/ps5")
    assert [(p.kind, p.price) for p in ps] == [("buy_now", 420.0), ("auction", 150.0)]
    assert ps[1].end_date == datetime(2026, 12, 12, 17, 30)


@pytest.mark.parametrize("parser,fixture,url,expected", [
    ("brack", "brack_cards.html", "https://www.brack.ch/search?query=ps5", [("Sony PlayStation 5 Slim 1TB", 469.0), ("Sony DualSense Controller", 64.9)]),
    ("interdiscount", "interdiscount_jsonld.html", "https://www.interdiscount.ch/fr/search?search=ps5", [("Sony PlayStation 5 Slim Digital", 399.0)]),
    ("mediamarkt", "mediamarkt_cards.html", "https://www.mediamarkt.ch/fr/search.html?query=ps5", [("Sony PlayStation 5 Slim", 499.0), ("Manette PS5", 59.95)]),
    ("fnac", "fnac_cards.html", "https://www.fnac.ch/SearchResult/ResultList.aspx?Search=ps5", [("Sony PlayStation 5 Slim 1 To", 489.0), ("Marvel's Spider-Man 2 PS5", 59.9)]),
])
def test_site_parsers(parser, fixture, url, expected):
    ps = PARSERS[parser]().parse(load(fixture), url)
    assert [(p.title, p.price) for p in ps] == expected
    assert all(p.url.startswith("https://") for p in ps)


def test_empty_and_shell_pages():
    s = PARSERS["galaxus"]()
    assert s.parse(load("js_shell.html"), "https://www.digitec.ch/x") == []
    assert s.is_empty_result(load("no_results.html")) and not s.is_empty_result(load("js_shell.html"))
