"""Interface web : pages Jinja2 + fragments HTMX."""
from __future__ import annotations

import json
import re
from datetime import timezone
from urllib.parse import urlsplit

import markdown
from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlmodel import Session, select

from . import config, scanner, scheduler as sched, settings_store as st
from .db import get_session
from .matching import fmt_chf
from .models import Category, Offer, ScanLog, SearchLink, Site, WishItem, utcnow
from .telegram import TelegramError, send_message
from scrapers import amazon
from scrapers.base import BlockedError, ScraperError

router = APIRouter()
templates = Jinja2Templates(directory=str(config.ROOT / "templates"))


def _local(dt):
    return dt.replace(tzinfo=timezone.utc).astimezone(config.TZ) if dt else None


templates.env.filters["chf"] = fmt_chf
templates.env.filters["local"] = lambda dt, fmt="%d.%m.%Y %H:%M": _local(dt).strftime(fmt) if dt else "—"
templates.env.filters["fromjson"] = lambda s: json.loads(s or "{}")


def _float(raw: str) -> float | None:
    raw = (raw or "").strip().replace(",", ".").replace("'", "")
    try:
        v = float(raw)
    except ValueError:
        return None
    return v if v >= 0 else None


def _opt_int(raw: str | None) -> int | None:
    """Les <select> HTMX envoient « category= » (vide) quand « Tous » est choisi."""
    return int(raw) if raw and raw.strip().isdigit() else None


def render(request: Request, name: str, **ctx):
    return templates.TemplateResponse(request, name, ctx)


# ============================================================ tableau de bord
def _offers_ctx(session: Session, category_id: int | None, site_id: int | None) -> dict:
    stmt = select(Offer).order_by(Offer.detected_at.desc()).limit(60)
    if category_id:
        stmt = stmt.where(Offer.category_id == category_id)
    if site_id:
        stmt = stmt.where(Offer.site_id == site_id)
    return {
        "offers": session.exec(stmt).all(),
        "sites": {s.id: s for s in session.exec(select(Site)).all()},
        "categories": {c.id: c for c in session.exec(select(Category)).all()},
        "wishes": {w.id: w for w in session.exec(select(WishItem)).all()},
    }


def _scan_ctx(session: Session) -> dict:
    last = session.exec(select(ScanLog).order_by(ScanLog.id.desc())).first()
    return {"running": scanner.is_running(), "last_scan": last}


@router.get("/", response_class=HTMLResponse)
def dashboard(request: Request, category: str = "", site: str = "", session: Session = Depends(get_session)):
    category, site = _opt_int(category), _opt_int(site)
    return render(request, "dashboard.html", active="dashboard", cat_filter=category, site_filter=site,
                  all_categories=session.exec(select(Category).order_by(Category.name)).all(),
                  all_sites=session.exec(select(Site).order_by(Site.name)).all(),
                  **_offers_ctx(session, category, site), **_scan_ctx(session))


@router.get("/offers", response_class=HTMLResponse)
def offers_partial(request: Request, category: str = "", site: str = "", session: Session = Depends(get_session)):
    category, site = _opt_int(category), _opt_int(site)
    return render(request, "_offers.html", **_offers_ctx(session, category, site))


@router.post("/scan", response_class=HTMLResponse)
def scan_now(request: Request, session: Session = Depends(get_session)):
    scanner.start_background_scan("manual")
    return render(request, "_scan_status.html", running=True, last_scan=None, just_started=True)


@router.get("/scan/status", response_class=HTMLResponse)
def scan_status(request: Request, session: Session = Depends(get_session)):
    ctx = _scan_ctx(session)
    resp = render(request, "_scan_status.html", **ctx)
    if not ctx["running"]:
        resp.headers["HX-Trigger"] = "scan-done"
    return resp


# ============================================================ liste d'envies
def _wishes_ctx(session: Session, edit_id: int | None = None, error: str | None = None) -> dict:
    return {
        "wishes": session.exec(select(WishItem).order_by(WishItem.keyword)).all(),
        "categories": session.exec(select(Category).order_by(Category.name)).all(),
        "sites": session.exec(select(Site).order_by(Site.name)).all(),
        "edit_id": edit_id, "error": error,
    }


def _site_ids(raw: list[str], session: Session) -> str:
    valid = {str(s.id) for s in session.exec(select(Site)).all()}
    chosen = [x for x in raw if x in valid]
    return "" if len(chosen) in (0, len(valid)) else ",".join(chosen)


@router.get("/wishes", response_class=HTMLResponse)
def wishes_page(request: Request, session: Session = Depends(get_session)):
    return render(request, "wishlist.html", active="wishes", **_wishes_ctx(session))


@router.post("/wishes", response_class=HTMLResponse)
async def wish_create(request: Request, session: Session = Depends(get_session)):
    f = await request.form()
    keyword, price = (f.get("keyword") or "").strip(), _float(f.get("max_price", ""))
    if not keyword or price is None or price <= 0:
        return render(request, "_wish_list.html", **_wishes_ctx(session, error="Mot-clé et prix max (> 0) obligatoires."))
    session.add(WishItem(keyword=keyword, max_price=price, exclude_words=(f.get("exclude_words") or "").strip(),
                         category_id=int(f["category_id"]) if (f.get("category_id") or "").isdigit() else None,
                         site_ids=_site_ids(f.getlist("site_ids"), session)))
    session.commit()
    return render(request, "_wish_list.html", **_wishes_ctx(session))


@router.get("/wishes/{wid}/edit", response_class=HTMLResponse)
def wish_edit(wid: int, request: Request, session: Session = Depends(get_session)):
    return render(request, "_wish_list.html", **_wishes_ctx(session, edit_id=wid))


@router.get("/wishes/list", response_class=HTMLResponse)
def wish_list(request: Request, session: Session = Depends(get_session)):
    return render(request, "_wish_list.html", **_wishes_ctx(session))


@router.post("/wishes/{wid}", response_class=HTMLResponse)
async def wish_update(wid: int, request: Request, session: Session = Depends(get_session)):
    w = session.get(WishItem, wid)
    f = await request.form()
    price = _float(f.get("max_price", ""))
    if w is None or not (f.get("keyword") or "").strip() or price is None or price <= 0:
        return render(request, "_wish_list.html", **_wishes_ctx(session, edit_id=wid, error="Mot-clé et prix max (> 0) obligatoires."))
    w.keyword, w.max_price = f["keyword"].strip(), price
    w.exclude_words = (f.get("exclude_words") or "").strip()
    w.category_id = int(f["category_id"]) if (f.get("category_id") or "").isdigit() else None
    w.site_ids = _site_ids(f.getlist("site_ids"), session)
    session.add(w)
    session.commit()
    return render(request, "_wish_list.html", **_wishes_ctx(session))


@router.post("/wishes/{wid}/toggle", response_class=HTMLResponse)
def wish_toggle(wid: int, request: Request, session: Session = Depends(get_session)):
    w = session.get(WishItem, wid)
    if w:
        w.active = not w.active
        session.add(w)
        session.commit()
    return render(request, "_wish_list.html", **_wishes_ctx(session))


@router.delete("/wishes/{wid}", response_class=HTMLResponse)
def wish_delete(wid: int, request: Request, session: Session = Depends(get_session)):
    w = session.get(WishItem, wid)
    if w:
        for o in session.exec(select(Offer).where(Offer.wish_item_id == wid)).all():
            o.wish_item_id = None  # l'historique des offres reste consultable
            session.add(o)
        session.delete(w)
        session.commit()
    return render(request, "_wish_list.html", **_wishes_ctx(session))


# ============================================================ paramètres
def _amazon_ctx() -> dict:
    return {"amazon_ok": amazon.is_configured(), "amazon_missing": amazon.missing_credentials()}


def _sites_ctx(session: Session, test: dict | None = None, error: str | None = None) -> dict:
    return {"sites": session.exec(select(Site).order_by(Site.id)).all(), "test": test, "site_error": error,
            "test_query": st.get(session, "test_query"), "margin": st.get(session, "amazon_margin_pct") or "0",
            "margin_error": None, **_amazon_ctx()}


def _links_ctx(session: Session, error: str | None = None) -> dict:
    return {"links": session.exec(select(SearchLink).order_by(SearchLink.id)).all(),
            "link_sites": session.exec(select(Site).where(Site.parser != "amazon").order_by(Site.name)).all(),
            "site_names": {s.id: s.name for s in session.exec(select(Site)).all()},
            "link_categories": session.exec(select(Category).order_by(Category.name)).all(),
            "cat_names": {c.id: c.name for c in session.exec(select(Category)).all()}, "link_error": error}


def _cats_ctx(session: Session, error: str | None = None) -> dict:
    return {"categories": session.exec(select(Category).order_by(Category.name)).all(), "cat_error": error}


def _schedule_ctx(session: Session, error: str | None = None, saved: bool = False) -> dict:
    times = st.scan_times(session)
    return {"times": (times + [""] * 4)[:4] if len(times) <= 4 else times, "sched_error": error, "sched_saved": saved}


def _telegram_ctx(session: Session, message: str | None = None, ok: bool = True) -> dict:
    token = st.get(session, "telegram_token")
    return {"token_set": bool(token), "token_hint": ("…" + token[-4:]) if token else "", "chat_id": st.get(session, "telegram_chat_id"),
            "notify_empty": st.get_bool(session, "notify_empty"), "tg_message": message, "tg_ok": ok}


@router.get("/settings", response_class=HTMLResponse)
def settings_page(request: Request, session: Session = Depends(get_session)):
    return render(request, "settings.html", active="settings", **_sites_ctx(session), **_links_ctx(session),
                  **_cats_ctx(session), **_schedule_ctx(session), **_telegram_ctx(session))


# ---- sites
@router.post("/settings/sites/{sid}/toggle", response_class=HTMLResponse)
def site_toggle(sid: int, request: Request, session: Session = Depends(get_session)):
    s = session.get(Site, sid)
    if s:
        s.active = not s.active
        session.add(s)
        session.commit()
    return render(request, "_sites.html", **_sites_ctx(session))


@router.post("/settings/sites/{sid}/url", response_class=HTMLResponse)
def site_url(sid: int, request: Request, search_url_template: str = Form(""), session: Session = Depends(get_session)):
    s, tpl = session.get(Site, sid), search_url_template.strip()
    err = None
    if s is None:
        err = "Site introuvable."
    elif "{query}" not in tpl or not tpl.startswith(("http://", "https://")):
        err = "L'URL doit commencer par http(s):// et contenir {query}."
    else:
        s.search_url_template = tpl
        session.add(s)
        session.commit()
    return render(request, "_sites.html", **_sites_ctx(session, error=err))


@router.post("/settings/sites/{sid}/reset", response_class=HTMLResponse)
def site_reset(sid: int, request: Request, session: Session = Depends(get_session)):
    s = session.get(Site, sid)
    if s:
        s.status, s.consecutive_errors, s.cooldown_until, s.last_error = "ok", 0, None, None
        session.add(s)
        session.commit()
    return render(request, "_sites.html", **_sites_ctx(session))


@router.post("/settings/sites/{sid}/test", response_class=HTMLResponse)
async def site_test(sid: int, request: Request, q: str = Form(""), session: Session = Depends(get_session)):
    s = session.get(Site, sid)
    q = q.strip() or st.get(session, "test_query") or "ps5"
    result: dict = {"site_id": sid, "query": q, "products": [], "error": None}
    if s is not None:
        try:
            result["products"] = await scanner.test_site(session, s, q)
            scanner.update_site_state(session, s, scanner.SiteReport(s.name, "ok"), False)
        except (ScraperError, RuntimeError) as e:
            result["error"] = str(e)
            if not isinstance(e, ScraperError) or "identifiants" not in str(e):
                scanner.update_site_state(session, s, scanner.SiteReport(s.name, "error", error=str(e)), isinstance(e, BlockedError))
        session.commit()
    return render(request, "_site_test.html", t=result, **_amazon_ctx())


@router.post("/settings/amazon", response_class=HTMLResponse)
def amazon_margin(request: Request, margin: str = Form("0"), session: Session = Depends(get_session)):
    v = _float(margin)
    ctx = _sites_ctx(session)
    if v is None or v > 100:
        ctx["margin_error"] = "Entrez un pourcentage entre 0 et 100."
    else:
        st.set_(session, "amazon_margin_pct", str(v))
        ctx["margin"] = str(v)
    return render(request, "_sites.html", **ctx)


# ---- liens de recherche
@router.post("/settings/links", response_class=HTMLResponse)
def link_create(request: Request, url: str = Form(""), site_id: int = Form(0), category_id: str = Form(""), label: str = Form(""),
                max_price: str = Form(""), session: Session = Depends(get_session)):
    url, site = url.strip(), session.get(Site, site_id)
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc or site is None:
        return render(request, "_links.html", **_links_ctx(session, "URL complète (http/https) et site obligatoires."))
    if site.parser != "amazon" and site.base_url:
        base_host = urlsplit(site.base_url).netloc.removeprefix("www.")
        if base_host not in parts.netloc:
            return render(request, "_links.html", **_links_ctx(session, f"Cette URL n'appartient pas à {site.name} ({base_host})."))
    mp = _float(max_price)
    session.add(SearchLink(url=url, site_id=site.id, label=label.strip(), max_price=mp if mp else None,
                           category_id=int(category_id) if category_id.isdigit() else None))
    session.commit()
    return render(request, "_links.html", **_links_ctx(session))


@router.post("/settings/links/{lid}/toggle", response_class=HTMLResponse)
def link_toggle(lid: int, request: Request, session: Session = Depends(get_session)):
    l = session.get(SearchLink, lid)
    if l:
        l.active = not l.active
        session.add(l)
        session.commit()
    return render(request, "_links.html", **_links_ctx(session))


@router.delete("/settings/links/{lid}", response_class=HTMLResponse)
def link_delete(lid: int, request: Request, session: Session = Depends(get_session)):
    l = session.get(SearchLink, lid)
    if l:
        for o in session.exec(select(Offer).where(Offer.search_link_id == lid)).all():
            o.search_link_id = None
            session.add(o)
        session.delete(l)
        session.commit()
    return render(request, "_links.html", **_links_ctx(session))


# ---- catégories
@router.post("/settings/categories", response_class=HTMLResponse)
def cat_create(request: Request, name: str = Form(""), session: Session = Depends(get_session)):
    name = name.strip()
    if not name:
        return render(request, "_categories.html", **_cats_ctx(session, "Nom obligatoire."))
    if session.exec(select(Category).where(Category.name == name)).first():
        return render(request, "_categories.html", **_cats_ctx(session, "Cette catégorie existe déjà."))
    session.add(Category(name=name))
    session.commit()
    return render(request, "_categories.html", **_cats_ctx(session))


@router.post("/settings/categories/{cid}", response_class=HTMLResponse)
def cat_rename(cid: int, request: Request, name: str = Form(""), session: Session = Depends(get_session)):
    c, name = session.get(Category, cid), name.strip()
    if c and name and not session.exec(select(Category).where(Category.name == name, Category.id != cid)).first():
        c.name = name
        session.add(c)
        session.commit()
        return render(request, "_categories.html", **_cats_ctx(session))
    return render(request, "_categories.html", **_cats_ctx(session, "Nom vide ou déjà utilisé."))


@router.delete("/settings/categories/{cid}", response_class=HTMLResponse)
def cat_delete(cid: int, request: Request, session: Session = Depends(get_session)):
    for model in (WishItem, SearchLink, Offer):
        for row in session.exec(select(model).where(model.category_id == cid)).all():
            row.category_id = None
            session.add(row)
    c = session.get(Category, cid)
    if c:
        session.delete(c)
    session.commit()
    return render(request, "_categories.html", **_cats_ctx(session))


# ---- horaires
@router.post("/settings/schedule", response_class=HTMLResponse)
async def schedule_save(request: Request, session: Session = Depends(get_session)):
    f = await request.form()
    raw = [v.strip() for v in f.getlist("times") if v.strip()]
    times = sched.parse_times(",".join(raw))
    if not times or len(times) != len(set(raw)) or len(times) < len(raw):
        return render(request, "_schedule.html", **{**_schedule_ctx(session), "sched_error": "Horaires invalides ou en double (format HH:MM)."})
    st.set_(session, "scan_times", ",".join(times))
    sched.apply_schedule(times)
    return render(request, "_schedule.html", **_schedule_ctx(session, saved=True))


# ---- Telegram
@router.post("/settings/telegram", response_class=HTMLResponse)
def telegram_save(request: Request, token: str = Form(""), chat_id: str = Form(""), notify_empty: str = Form(""),
                  session: Session = Depends(get_session)):
    if token.strip():  # champ vide = on garde le token existant
        st.set_(session, "telegram_token", token.strip())
    st.set_(session, "telegram_chat_id", chat_id.strip())
    st.set_(session, "notify_empty", "1" if notify_empty else "0")
    return render(request, "_telegram.html", **_telegram_ctx(session, "Paramètres enregistrés."))


@router.post("/settings/telegram/test", response_class=HTMLResponse)
async def telegram_test(request: Request, session: Session = Depends(get_session)):
    try:
        await send_message(st.get(session, "telegram_token"), st.get(session, "telegram_chat_id"),
                           "✅ <b>Veille bonnes affaires</b> : message de test réussi.")
        ctx = _telegram_ctx(session, "Message de test envoyé : vérifiez Telegram.")
    except TelegramError as e:
        ctx = _telegram_ctx(session, f"Échec : {e}", ok=False)
    return render(request, "_telegram.html", **ctx)


# ============================================================ journal & aide
@router.get("/logs", response_class=HTMLResponse)
def logs_page(request: Request, session: Session = Depends(get_session)):
    logs = session.exec(select(ScanLog).order_by(ScanLog.id.desc()).limit(50)).all()
    return render(request, "logs.html", active="logs", logs=logs, running=scanner.is_running())


@router.get("/readme", response_class=HTMLResponse)
def readme(request: Request):
    path = config.ROOT / "README.md"
    text = path.read_text(encoding="utf-8") if path.exists() else "README introuvable."
    body = markdown.markdown(text, extensions=["toc", "fenced_code", "tables"], extension_configs={"toc": {"slugify": _slug}})
    return render(request, "readme.html", active="", body=body)


def _slug(value: str, sep: str) -> str:
    import unicodedata
    v = "".join(c for c in unicodedata.normalize("NFKD", value) if not unicodedata.combining(c)).lower()
    return re.sub(r"[^a-z0-9]+", sep, v).strip(sep)
