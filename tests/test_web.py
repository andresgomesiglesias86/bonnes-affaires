import json

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlmodel import select

from app import scanner, settings_store as st
from app.main import app
from app.models import Category, Offer, ScanLog, SearchLink, Site, WishItem
from scrapers.base import BlockedError, Product


@pytest.fixture
def client():
    with TestClient(app) as c:  # déclenche lifespan : init_db + planificateur
        yield c


def test_pages_render(client):
    for path in ("/", "/wishes", "/settings", "/logs", "/health"):
        r = client.get(path)
        assert r.status_code == 200, path
    assert "Scanner maintenant" in client.get("/").text
    s = client.get("/settings").text
    for name in ("Digitec", "Galaxus", "Ricardo", "Brack", "Interdiscount", "MediaMarkt", "Fnac Suisse"):
        assert name in s
    assert "Amazon : identifiants manquants" in s and "/readme#activer-amazon" in s


def test_wish_crud(client, db):
    r = client.post("/wishes", data={"keyword": "PS5 Slim", "max_price": "450,50", "exclude_words": "occasion, coque", "category_id": "1"})
    assert r.status_code == 200 and "PS5 Slim" in r.text
    w = db.exec(select(WishItem)).one()
    assert w.max_price == 450.5 and w.site_ids == "" and w.category_id == 1
    assert "Mot-clé et prix max" in client.post("/wishes", data={"keyword": "", "max_price": "x"}).text
    assert "value=\"PS5 Slim\"" in client.get(f"/wishes/{w.id}/edit").text
    sid = db.exec(select(Site).where(Site.key == "digitec")).one().id
    client.post(f"/wishes/{w.id}", data={"keyword": "PS5", "max_price": "400", "site_ids": [str(sid)]})
    db.expire_all()
    w = db.get(WishItem, w.id)
    assert (w.keyword, w.max_price, w.site_ids) == ("PS5", 400.0, str(sid))
    client.post(f"/wishes/{w.id}/toggle")
    db.expire_all()
    assert db.get(WishItem, w.id).active is False
    client.delete(f"/wishes/{w.id}")
    assert db.exec(select(WishItem)).all() == []


def test_site_settings(client, db):
    s = db.exec(select(Site).where(Site.key == "brack")).one()
    client.post(f"/settings/sites/{s.id}/toggle")
    db.expire_all()
    assert db.get(Site, s.id).active is False
    assert "doit commencer" in client.post(f"/settings/sites/{s.id}/url", data={"search_url_template": "https://x.ch/?q=1"}).text
    client.post(f"/settings/sites/{s.id}/url", data={"search_url_template": "https://www.brack.ch/s?q={query}"})
    db.expire_all()
    assert db.get(Site, s.id).search_url_template == "https://www.brack.ch/s?q={query}"


def test_test_site_button(client, db, monkeypatch):
    async def fake(session, site, q, limit=5):
        return [Product(f"Produit {i} {q}", 10.0 + i, f"https://x.ch/{i}") for i in range(5)]
    monkeypatch.setattr(scanner, "test_site", fake)
    s = db.exec(select(Site).where(Site.key == "digitec")).one()
    r = client.post(f"/settings/sites/{s.id}/test", data={"q": "ps5"})
    assert r.text.count("<li") == 5 and "Produit 0 ps5" in r.text

    async def blocked(session, site, q, limit=5):
        raise BlockedError("HTTP 403 (accès refusé)")
    monkeypatch.setattr(scanner, "test_site", blocked)
    r = client.post(f"/settings/sites/{s.id}/test", data={"q": "ps5"})
    assert "403" in r.text
    db.expire_all()
    assert db.get(Site, s.id).status == "error"  # affiché « en erreur » dans l'interface
    assert "en erreur" in client.get("/settings").text


def test_amazon_test_button_without_credentials(client, db):
    s = db.exec(select(Site).where(Site.key == "amazon")).one()
    r = client.post(f"/settings/sites/{s.id}/test", data={"q": "ps5"})
    assert "identifiants manquants" in r.text
    assert db.get(Site, s.id).status == "ok"  # pas de faux « en erreur » : c'est un module non configuré


def test_amazon_margin(client, db):
    client.post("/settings/amazon", data={"margin": "12,5"})
    assert st.get_float(db, "amazon_margin_pct") == 12.5
    assert "entre 0 et 100" in client.post("/settings/amazon", data={"margin": "abc"}).text


def test_links_categories_schedule_telegram(client, db):
    ric = db.exec(select(Site).where(Site.key == "ricardo")).one()
    bad = client.post("/settings/links", data={"url": "https://www.digitec.ch/x", "site_id": ric.id})
    assert "appartient pas" in bad.text
    client.post("/settings/links", data={"url": "https://www.ricardo.ch/fr/s/ps5/?price_to=300", "site_id": ric.id, "max_price": "300", "label": "PS5 < 300"})
    link = db.exec(select(SearchLink)).one()
    assert link.max_price == 300 and link.site_id == ric.id
    client.delete(f"/settings/links/{link.id}")
    assert db.exec(select(SearchLink)).all() == []

    client.post("/settings/categories", data={"name": "Casques"})
    assert "existe déjà" in client.post("/settings/categories", data={"name": "Casques"}).text
    cat = db.exec(select(Category).where(Category.name == "Casques")).one()
    client.post(f"/settings/categories/{cat.id}", data={"name": "Audio"})
    client.delete(f"/settings/categories/{cat.id}")
    assert db.exec(select(Category).where(Category.name == "Audio")).first() is None

    from app.scheduler import scheduler
    assert sorted(j.id for j in scheduler.get_jobs()) == ["scan_08:00", "scan_12:00", "scan_17:00", "scan_21:00"]
    r = client.post("/settings/schedule", data={"times": ["07:30", "13:00", "", ""]})
    assert "enregistrés" in r.text
    assert sorted(j.id for j in scheduler.get_jobs()) == ["scan_07:30", "scan_13:00"]
    assert "invalides" in client.post("/settings/schedule", data={"times": ["25:99"]}).text
    assert str(scheduler.timezone) == "Europe/Zurich"

    client.post("/settings/telegram", data={"token": "111:SECRET9999", "chat_id": "42", "notify_empty": "1"})
    assert st.get(db, "telegram_token") == "111:SECRET9999" and st.get_bool(db, "notify_empty")
    page = client.get("/settings").text
    assert "SECRET9999" not in page.replace("…9999", "") and "…9999" in page  # token jamais réaffiché en clair
    client.post("/settings/telegram", data={"token": "", "chat_id": "43"})
    assert st.get(db, "telegram_token") == "111:SECRET9999" and st.get(db, "telegram_chat_id") == "43"


def test_telegram_test_message(client, monkeypatch):
    sent = []

    async def fake(token, chat, text, client=None):
        sent.append((token, chat, text))
    from app import web
    monkeypatch.setattr(web, "send_message", fake)
    client.post("/settings/telegram", data={"token": "1:T", "chat_id": "9"})
    assert "Message de test envoyé" in client.post("/settings/telegram/test").text and sent[0][:2] == ("1:T", "9")

    async def boom(*a, **k):
        raise web.TelegramError("chat not found")
    monkeypatch.setattr(web, "send_message", boom)
    assert "chat not found" in client.post("/settings/telegram/test").text


def test_dashboard_filters_and_scan(client, db, monkeypatch):
    ric = db.exec(select(Site).where(Site.key == "ricardo")).one()
    dig = db.exec(select(Site).where(Site.key == "digitec")).one()
    db.add(Offer(title="PS5 enchère", price=150, url="https://r/1", url_key="r/1", site_id=ric.id, kind="auction", category_id=1))
    db.add(Offer(title="PS5 Digitec", price=399, url="https://d/1", url_key="d/1", site_id=dig.id, category_id=2))
    db.commit()
    all_ = client.get("/").text
    assert "PS5 enchère" in all_ and "PS5 Digitec" in all_ and "🔨 Enchère" in all_
    only = client.get(f"/offers?site={ric.id}").text
    assert "PS5 enchère" in only and "PS5 Digitec" not in only
    assert "PS5 Digitec" not in client.get("/offers?category=1").text
    both_empty = client.get("/offers?category=&site=").text  # valeurs vides envoyées par les <select> « Tous »
    assert "PS5 enchère" in both_empty and "PS5 Digitec" in both_empty

    started = []
    monkeypatch.setattr(scanner, "start_background_scan", lambda trig="manual": started.append(trig) or True)
    r = client.post("/scan")
    assert started == ["manual"] and "Scan en cours" in r.text and 'hx-get="/scan/status"' in r.text
    r = client.get("/scan/status")
    assert r.headers.get("HX-Trigger") == "scan-done" and "Scanner maintenant" in r.text


def test_logs_page_shows_details(client, db):
    db.add(ScanLog(status="partial", new_offers=2, notified=2, details=json.dumps(
        {"sites": [{"site": "Ricardo", "status": "error", "queries": 1, "seen": 0, "matched": 0, "seconds": 1.2, "error": "HTTP 403"}], "telegram": "2 offre(s) envoyée(s)"})))
    db.commit()
    t = client.get("/logs").text
    assert "HTTP 403" in t and "Ricardo" in t and "Partiel" in t and "Telegram" in t


def test_readme_anchors_and_auth(client, monkeypatch):
    body = client.get("/readme").text
    assert 'id="activer-amazon"' in body and 'id="telegram-creer-le-bot-et-recuperer-le-chat-id"' in body
    from app import config
    monkeypatch.setattr(config, "APP_PASSWORD", "pw")
    assert client.get("/").status_code == 401 and client.get("/health").status_code == 200
    assert client.get("/", auth=("admin", "pw")).status_code == 200
    assert client.get("/", auth=("admin", "bad")).status_code == 401
