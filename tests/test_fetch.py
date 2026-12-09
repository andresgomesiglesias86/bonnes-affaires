from pathlib import Path

import httpx
import pytest

from scrapers import PARSERS, browser, fetch
from scrapers.base import BlockedError, ScraperError
from scrapers.http import SiteSession

FIX = Path(__file__).parent / "fixtures"
URL = "https://www.digitec.ch/fr/search?q=ps5"


def session(handler):
    return SiteSession("Digitec", httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=True))


def page(name):
    return (FIX / name).read_text(encoding="utf-8")


async def test_retry_then_success():
    calls = []

    def h(req):
        calls.append(1)
        return httpx.Response(503) if len(calls) == 1 else httpx.Response(200, text=page("digitec_jsonld.html"))
    ps = await fetch.fetch_products(PARSERS["galaxus"](), session(h), URL)
    assert len(calls) == 2 and len(ps) == 2


async def test_max_two_attempts_then_error():
    calls = []

    def h(req):
        calls.append(1)
        raise httpx.ReadTimeout("t", request=req)
    with pytest.raises(ScraperError, match="2 essais"):
        await fetch.fetch_products(PARSERS["galaxus"](), session(h), URL)
    assert len(calls) == 2


@pytest.mark.parametrize("status", [403, 429])
async def test_blocked_status_not_retried(status):
    calls = []

    def h(req):
        calls.append(1)
        return httpx.Response(status)
    with pytest.raises(BlockedError):
        await fetch.fetch_products(PARSERS["galaxus"](), session(h), URL)
    assert len(calls) == 1


async def test_captcha_page_marks_blocked_without_browser(monkeypatch):
    async def no_browser(url):
        raise AssertionError("ne doit pas forcer le passage")
    monkeypatch.setattr(browser, "render", no_browser)
    with pytest.raises(BlockedError, match="captcha"):
        await fetch.fetch_products(PARSERS["galaxus"](), session(lambda r: httpx.Response(200, text=page("blocked.html"))), URL)


async def test_browser_fallback_when_page_has_no_products(monkeypatch):
    rendered = []

    async def fake_render(url):
        rendered.append(url)
        return page("galaxus_cards.html")
    monkeypatch.setattr(browser, "render", fake_render)
    monkeypatch.setattr(browser, "available", lambda: True)
    ps = await fetch.fetch_products(PARSERS["galaxus"](), session(lambda r: httpx.Response(200, text=page("js_shell.html"))), URL, allow_browser=True)
    assert rendered == [URL] and len(ps) == 2


async def test_no_browser_when_search_is_legitimately_empty(monkeypatch):
    async def boom(url):
        raise AssertionError("pas de navigateur pour une recherche vide")
    monkeypatch.setattr(browser, "render", boom)
    monkeypatch.setattr(browser, "available", lambda: True)
    assert await fetch.fetch_products(PARSERS["galaxus"](), session(lambda r: httpx.Response(200, text=page("no_results.html"))), URL, allow_browser=True) == []


async def test_browser_disabled_returns_empty():
    assert await fetch.fetch_products(PARSERS["galaxus"](), session(lambda r: httpx.Response(200, text=page("js_shell.html"))), URL, allow_browser=False) == []


async def test_delay_between_requests(monkeypatch):
    from scrapers import http
    sleeps = []

    async def fake_sleep(s):
        sleeps.append(s)
    monkeypatch.setattr(http.asyncio, "sleep", fake_sleep)
    monkeypatch.setattr(http, "DELAY_RANGE", (2.0, 5.0))
    s = session(lambda r: httpx.Response(200, text="ok"))
    await s.get(URL)
    await s.get(URL)
    assert len(sleeps) == 1 and 1.5 < sleeps[0] <= 5.0  # 2–5 s entre deux requêtes (première immédiate)
