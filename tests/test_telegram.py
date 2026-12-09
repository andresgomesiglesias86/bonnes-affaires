import json
import re
from datetime import datetime

import httpx
import pytest

from app.telegram import Entry, TelegramError, build_messages, send_all, send_message


def entry(i=0, wish="PS5", site="Digitec", price=399.0, **kw):
    return Entry(wish=wish, wish_max=450.0, site=site, title=f"Sony PlayStation 5 <Slim> & co #{i}", price=price,
                 url=f"https://www.digitec.ch/p/{i}?a=1&b=2", **kw)


def test_grouped_html_escaped_single_message():
    msgs = build_messages([entry(1), entry(2, site="Brack"), entry(3, wish="Switch", price=199.5)])
    assert len(msgs) == 1
    m = msgs[0]
    assert "3 bonnes affaires" in m
    assert m.index("PS5") < m.index("Digitec") < m.index("Brack") < m.index("Switch")  # envie > site
    assert "&lt;Slim&gt; &amp; co" in m and 'href="https://www.digitec.ch/p/1?a=1&amp;b=2"' in m
    assert "<b>399.– CHF</b>" in m and "max 450.– CHF" in m and "199.50 CHF" in m


def test_amazon_two_prices_auction_and_drop():
    e1 = entry(1, site="Amazon", orig_price=479.0, orig_currency="EUR", orig_label="amazon.de", price=449.0)
    e2 = entry(2, site="Ricardo", kind="auction", end_date=datetime(2026, 12, 12, 17, 30))
    e3 = entry(3, prev_price=450.0, price=399.0)
    m = build_messages([e1, e2, e3])[0]
    assert "449.– CHF</b> (≈ 479 € sur amazon.de)" in m
    assert "🔨 enchère (prix actuel), fin 12.12 18:30" in m  # converti en heure de Zurich
    assert "↘ baisse (avant 450.– CHF)" in m


def test_splits_over_4096_and_keeps_all_entries():
    entries = [entry(i, wish=f"Envie {i % 3}", site=f"Site {i % 2}") for i in range(80)]
    msgs = build_messages(entries)
    assert len(msgs) > 1 and all(len(m) <= 4096 for m in msgs)
    assert sum(len(re.findall(r"^• <a ", m, re.M)) for m in msgs) == 80
    assert msgs[0].rstrip().endswith(f"<i>(1/{len(msgs)})</i>")
    # chaque message ouvre avec son contexte (envie) même après découpage
    assert all("🎯" in m for m in msgs)


def test_empty():
    assert build_messages([]) == []


async def test_send_message_payload_and_errors():
    seen = {}

    def handler(req: httpx.Request):
        seen["url"], seen["body"] = str(req.url), json.loads(req.content)
        return httpx.Response(200, json={"ok": True})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
        await send_message("123:ABC", "42", "<b>x</b>", c)
    assert seen["url"].endswith("/bot123:ABC/sendMessage")
    assert seen["body"] == {"chat_id": "42", "text": "<b>x</b>", "parse_mode": "HTML", "disable_web_page_preview": True}

    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(400, json={"description": "chat not found"}))) as c:
        with pytest.raises(TelegramError, match="chat not found"):
            await send_all("t", "1", ["x"], c)
    with pytest.raises(TelegramError, match="manquant"):
        await send_message("", "", "x")


async def test_network_error_does_not_leak_token():
    def boom(req):
        raise httpx.ConnectError("boom", request=req)
    async with httpx.AsyncClient(transport=httpx.MockTransport(boom)) as c:
        with pytest.raises(TelegramError) as ei:
            await send_message("SECRET:TOKEN", "1", "x", c)
    assert "SECRET" not in str(ei.value)
