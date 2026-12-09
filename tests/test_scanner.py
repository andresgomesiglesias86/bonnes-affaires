import json
from pathlib import Path

import httpx
import pytest
from sqlmodel import select

from app import scanner, settings_store as st
from app.models import NotificationSent, Offer, ScanLog, SearchLink, Site, WishItem
from scrapers.base import BlockedError, Product, ScraperError

FIX = Path(__file__).parent / "fixtures"


class FakeTelegram:
    """Transport httpx simulé pour l'API Bot."""
    def __init__(self, fail=False):
        self.sent, self.fail = [], fail

    def client(self):
        def handler(req):
            if self.fail:
                return httpx.Response(401, json={"description": "Unauthorized"})
            self.sent.append(json.loads(req.content)["text"])
            return httpx.Response(200, json={"ok": True})
        return httpx.AsyncClient(transport=httpx.MockTransport(handler))


@pytest.fixture
def setup(db, monkeypatch):
    st.set_(db, "telegram_token", "1:T")
    st.set_(db, "telegram_chat_id", "99")
    for s in db.exec(select(Site)).all():
        s.active = s.key in ("digitec", "ricardo")
        db.add(s)
    db.add(WishItem(keyword="playstation 5", max_price=450, exclude_words="coque, manette"))
    db.commit()
    state = {"prices": {"digitec": 399.0}, "fail": {}}

    async def fake_fetch(scraper, session, url):
        key = "digitec" if "digitec" in url else "ricardo"
        if key in state["fail"]:
            raise state["fail"][key]
        if key == "digitec":
            return [Product("Sony PlayStation 5 Slim", state["prices"]["digitec"], "https://www.digitec.ch/fr/s1/product/ps5-1?utm_source=x"),
                    Product("Sony PlayStation 5 Slim", 999, "https://www.digitec.ch/fr/s1/product/ps5-2"),  # trop cher
                    Product("Coque PlayStation 5", 20, "https://www.digitec.ch/fr/s1/product/coque-3"),  # mot exclu
                    Product("Manette PS5", 20, "https://www.digitec.ch/fr/s1/product/m-4")]  # ne contient pas le mot-clé
        return [Product("PlayStation 5 enchère", 150, "https://www.ricardo.ch/fr/a/1/", kind="auction")]
    monkeypatch.setattr(scanner, "fetch_products", fake_fetch)
    return state


def last_log(db):
    db.expire_all()
    row = db.exec(select(ScanLog).order_by(ScanLog.id.desc())).first()
    return row, json.loads(row.details)


async def test_scan_notifies_once_then_only_on_price_drop(db, setup):
    tg = FakeTelegram()
    async with tg.client() as c:
        await scanner.run_scan("manual", c)
        assert len(tg.sent) == 1
        assert "399.– CHF" in tg.sent[0] and "enchère" in tg.sent[0] and "Coque" not in tg.sent[0] and "999" not in tg.sent[0]
        row, det = last_log(db)
        assert row.notified == 2 and row.new_offers == 2 and row.status == "ok"

        await scanner.run_scan("manual", c)  # même prix : rien de nouveau
        assert len(tg.sent) == 1

        setup["prices"]["digitec"] = 379.0  # baisse
        await scanner.run_scan("manual", c)
        assert len(tg.sent) == 2 and "379.– CHF" in tg.sent[1] and "avant 399.–" in tg.sent[1]

        setup["prices"]["digitec"] = 389.0  # remontée (mais < max) : pas de renvoi
        await scanner.run_scan("manual", c)
        assert len(tg.sent) == 2
    assert db.exec(select(Offer)).all().__len__() == 2  # dédup par URL normalisée (utm ignoré)


async def test_failing_site_does_not_block_others_and_is_flagged(db, setup):
    setup["fail"]["ricardo"] = BlockedError("HTTP 403")
    tg = FakeTelegram()
    async with tg.client() as c:
        await scanner.run_scan("manual", c)
    assert len(tg.sent) == 1 and "Sony PlayStation 5 Slim" in tg.sent[0]  # digitec a quand même répondu
    row, det = last_log(db)
    assert row.status == "partial"
    ric = db.exec(select(Site).where(Site.key == "ricardo")).one()
    assert ric.status == "error" and "403" in ric.last_error and ric.cooldown_until  # marqué « en erreur » sans insister

    # scan planifié : le site en erreur est ignoré (pas de forcing) ; scan manuel : on réessaie
    setup["fail"].pop("ricardo")
    async with tg.client() as c:
        await scanner.run_scan("scheduled", c)
        _, det = last_log(db)
        assert [s["status"] for s in det["sites"] if s["site"] == "Ricardo"] == ["skipped"]
        await scanner.run_scan("manual", c)
    db.expire_all()
    assert db.exec(select(Site).where(Site.key == "ricardo")).one().status == "ok"


async def test_generic_errors_flag_after_three_scans(db, setup):
    setup["fail"]["ricardo"] = ScraperError("timeout")
    async with FakeTelegram().client() as c:
        for _ in range(2):
            await scanner.run_scan("manual", c)
        db.expire_all()
        assert db.exec(select(Site).where(Site.key == "ricardo")).one().status == "ok"
        await scanner.run_scan("manual", c)
    db.expire_all()
    assert db.exec(select(Site).where(Site.key == "ricardo")).one().status == "error"


async def test_telegram_failure_keeps_offers_for_retry(db, setup):
    bad = FakeTelegram(fail=True)
    async with bad.client() as c:
        await scanner.run_scan("manual", c)
    row, det = last_log(db)
    assert row.status == "partial" and "ERREUR Telegram" in det["telegram"]
    assert db.exec(select(NotificationSent)).all() == []
    good = FakeTelegram()
    async with good.client() as c:
        await scanner.run_scan("manual", c)
    assert len(good.sent) == 1  # renvoyée au scan suivant


async def test_nothing_new_message_option(db, setup):
    tg = FakeTelegram()
    async with tg.client() as c:
        await scanner.run_scan("manual", c)
        await scanner.run_scan("manual", c)
        assert len(tg.sent) == 1
        st.set_(db, "notify_empty", "1")
        await scanner.run_scan("manual", c)
    assert len(tg.sent) == 2 and "Rien de nouveau" in tg.sent[1]


async def test_search_link_and_category_site_targeting(db, setup):
    digitec = db.exec(select(Site).where(Site.key == "digitec")).one()
    ricardo = db.exec(select(Site).where(Site.key == "ricardo")).one()
    w = db.exec(select(WishItem)).one()
    w.site_ids = str(ricardo.id)  # cette envie ne vise que Ricardo
    db.add(w)
    db.add(SearchLink(label="Digitec PS5 filtrée", url="https://www.digitec.ch/fr/search?q=ps5&filter=1", site_id=digitec.id, max_price=100))
    db.commit()
    jobs = scanner.build_jobs(db)
    assert [j.source[0] for j in jobs[digitec.id]] == ["link"] and [j.source[0] for j in jobs[ricardo.id]] == ["wish"]
    assert jobs[ricardo.id][0].url == "https://www.ricardo.ch/fr/s/playstation%205"


async def test_amazon_skipped_without_credentials_and_quota_error(db, setup, monkeypatch):
    amz = db.exec(select(Site).where(Site.key == "amazon")).one()
    amz.active = True
    db.add(amz)
    db.commit()
    async with FakeTelegram().client() as c:
        await scanner.run_scan("manual", c)
    _, det = last_log(db)
    a = [s for s in det["sites"] if s["site"].startswith("Amazon")][0]
    assert a["status"] == "skipped" and "manquants" in a["error"]

    from scrapers import amazon
    monkeypatch.setattr(amazon, "is_configured", lambda: True)

    async def rate(*_a, **_k):
        return 0.93
    monkeypatch.setattr(scanner.fx, "eur_to_chf", rate)

    async def limited(self, kw, count=10):
        raise amazon.AmazonRateLimited("amazon.de : quota dépassé (429)")
    monkeypatch.setattr(amazon.AmazonSource, "search", limited)
    async with FakeTelegram().client() as c:
        await scanner.run_scan("manual", c)
    db.expire_all()
    amz = db.exec(select(Site).where(Site.key == "amazon")).one()
    assert amz.status == "ok" and "429" in amz.last_error  # journalisé, pas de mise « en erreur », réessai au prochain scan


async def test_amazon_offer_flow(db, setup, monkeypatch):
    from scrapers import amazon
    amz = db.exec(select(Site).where(Site.key == "amazon")).one()
    amz.active = True
    db.add(amz)
    db.commit()
    monkeypatch.setattr(amazon, "is_configured", lambda: True)

    async def rate(*_a, **_k):
        return 0.93
    monkeypatch.setattr(scanner.fx, "eur_to_chf", rate)
    calls = []

    async def search(self, kw, count=10):
        calls.append(kw)
        return [Product("Sony PlayStation 5 Slim", round(479 * 0.93, 2), "https://www.amazon.de/dp/B0?tag=me-21", orig_price=479.0,
                        orig_currency="EUR", orig_label="amazon.de", canonical="amazon.de:B0")]
    monkeypatch.setattr(amazon.AmazonSource, "search", search)
    tg = FakeTelegram()
    async with tg.client() as c:
        await scanner.run_scan("manual", c)
    assert calls == ["playstation 5"] and "(≈ 479 € sur amazon.de)" in tg.sent[0] and "tag=me-21" in tg.sent[0]


async def test_concurrent_scan_refused(db, setup):
    async with scanner._lock:
        assert await scanner.run_scan("manual") is None
