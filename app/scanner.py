"""Orchestration d'un scan : récupération par site → correspondance → déduplication → Telegram."""
from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass, field, asdict
from datetime import timedelta

import httpx
from sqlmodel import Session, select

from . import config, fx, settings_store as st
from .db import engine
from .matching import matches_title, price_ok, url_key
from .models import (Category, NotificationSent, Offer, ScanLog, SearchLink, Site, WishItem, utcnow)
from .telegram import Entry, TelegramError, build_messages, send_all
from scrapers import PARSERS, amazon
from scrapers.base import BlockedError, Product, ScraperError, build_search_url
from scrapers.fetch import fetch_products
from scrapers.http import SiteSession

log = logging.getLogger("veille.scan")

ERROR_COOLDOWN = timedelta(hours=6)  # un site « en erreur » n'est pas retenté avant ce délai (scans planifiés)
ERRORS_BEFORE_FLAG = 3
_lock = asyncio.Lock()
_tasks: set[asyncio.Task] = set()


def is_running() -> bool:
    return _lock.locked()


@dataclass
class Job:
    """Une recherche à effectuer sur un site."""
    source: tuple[str, int]  # ("wish", id) | ("link", id)
    url: str  # URL de recherche (inutilisée pour Amazon)
    keyword: str | None
    exclude: str
    max_price: float | None
    label: str
    category_id: int | None


@dataclass
class SiteReport:
    site: str
    status: str = "ok"  # ok | error | skipped
    queries: int = 0
    seen: int = 0
    matched: int = 0
    seconds: float = 0.0
    error: str | None = None


def accepts(job: Job, p: Product) -> bool:
    if not p.available or not price_ok(p.price, job.max_price):
        return False
    if job.source[0] == "wish":
        return matches_title(p.title, job.keyword or "", job.exclude)
    return True


# ------------------------------------------------------------------ préparation des recherches
def build_jobs(session: Session) -> dict[int, list[Job]]:
    """site_id -> recherches, d'après les envies actives et les liens de recherche."""
    sites = {s.id: s for s in session.exec(select(Site).where(Site.active == True)).all()}  # noqa: E712
    jobs: dict[int, list[Job]] = {sid: [] for sid in sites}
    for w in session.exec(select(WishItem).where(WishItem.active == True)).all():  # noqa: E712
        targets = [int(x) for x in w.site_ids.split(",") if x.strip().isdigit()] or list(sites)
        for sid in targets:
            site = sites.get(sid)
            if not site:
                continue
            url = "" if site.parser == "amazon" else build_search_url(site.search_url_template, w.keyword) if site.search_url_template else ""
            if site.parser != "amazon" and not url:
                continue
            jobs[sid].append(Job(("wish", w.id), url, w.keyword, w.exclude_words, w.max_price, w.keyword, w.category_id))
    for l in session.exec(select(SearchLink).where(SearchLink.active == True)).all():  # noqa: E712
        if l.site_id in sites and sites[l.site_id].parser != "amazon":
            jobs[l.site_id].append(Job(("link", l.id), l.url, None, "", l.max_price, l.label or l.url, l.category_id))
    return jobs


# ------------------------------------------------------------------ récupération (async, sans accès DB)
async def scan_site(site: Site, jobs: list[Job], amazon_ctx: dict | None = None) -> tuple[SiteReport, list[tuple[Job, Product]]]:
    rep, found = SiteReport(site=site.name), []
    t0 = time.monotonic()
    done_ok = 0
    consecutive_fail = 0
    session = SiteSession(site.name)
    try:
        if site.parser == "amazon":
            src = amazon.AmazonSource(amazon_ctx["rate"], amazon_ctx["margin"])
            cache: dict[str, list[Product]] = {}  # une seule requête par mot-clé (regroupement)
            for job in jobs:
                kw = job.keyword.strip().lower()
                if kw not in cache:
                    rep.queries += 1
                    try:
                        cache[kw] = await src.search(job.keyword)
                    except amazon.AmazonRateLimited as e:
                        rep.error = str(e)  # pas de boucle : on réessaiera au prochain scan
                        rep.status = "error"
                        break
                    except ScraperError as e:
                        rep.error, consecutive_fail = str(e), consecutive_fail + 1
                        if consecutive_fail >= 2:
                            break
                        continue
                    done_ok += 1
                products = cache[kw]
                rep.seen += len(products)
                found += [(job, p) for p in products if accepts(job, p)]
        else:
            scraper = PARSERS[site.parser]()
            for job in jobs:
                rep.queries += 1
                try:
                    products = await fetch_products(scraper, session, job.url)
                except BlockedError as e:
                    rep.error = str(e)
                    rep.status = "error"
                    break  # on ne force pas
                except ScraperError as e:
                    rep.error, consecutive_fail = str(e), consecutive_fail + 1
                    log.warning("%s : %s", site.name, e)
                    if consecutive_fail >= 2:
                        break
                    continue
                consecutive_fail = 0
                done_ok += 1
                rep.seen += len(products)
                found += [(job, p) for p in products if accepts(job, p)]
    except Exception as e:  # noqa: BLE001 - un site ne doit jamais bloquer le scan entier
        log.exception("%s : erreur inattendue", site.name)
        rep.error = f"{type(e).__name__}: {e}"
    finally:
        await session.aclose()
    if rep.error and done_ok == 0:
        rep.status = "error"
    rep.matched = len(found)
    rep.seconds = round(time.monotonic() - t0, 1)
    return rep, found


# ------------------------------------------------------------------ état des sites
def update_site_state(session: Session, site: Site, rep: SiteReport, blocked_hint: bool) -> None:
    now = utcnow()
    if rep.status == "ok":
        site.status, site.consecutive_errors, site.last_error, site.cooldown_until, site.last_ok_at = "ok", 0, None, None, now
    elif rep.status == "error":
        if site.parser == "amazon" and rep.error and "429" in rep.error:
            site.last_error = rep.error  # quota : simple journalisation, le site n'est pas « en erreur »
        else:
            site.consecutive_errors += 1
            site.last_error = rep.error
            if blocked_hint or site.consecutive_errors >= ERRORS_BEFORE_FLAG:
                site.status = "error"
                site.cooldown_until = now + ERROR_COOLDOWN
    session.add(site)


# ------------------------------------------------------------------ enregistrement + déduplication (sync)
def record_matches(session: Session, matches: list[tuple[Job, Product, Site]]) -> tuple[list[Entry], list[tuple[Offer, float]], int]:
    """Crée/met à jour les offres. Retourne (entrées à notifier, [(offre, prix)] à marquer envoyés, nb de nouvelles offres)."""
    now = utcnow()
    cat_names = {c.id: c.name for c in session.exec(select(Category)).all()}
    by_key: dict[str, tuple[Entry, list[tuple[Offer, float]]]] = {}
    new_count = 0
    for job, p, site in sorted(matches, key=lambda m: m[0].source[0] != "wish"):  # envies avant liens
        key = p.canonical or url_key(p.url)
        wid = job.source[1] if job.source[0] == "wish" else None
        lid = job.source[1] if job.source[0] == "link" else None
        offer = session.exec(select(Offer).where(Offer.url_key == key, Offer.wish_item_id == wid, Offer.search_link_id == lid)).first()
        if offer is None:
            offer = Offer(title=p.title, price=p.price, url=p.url, url_key=key, site_id=site.id, wish_item_id=wid, search_link_id=lid)
            new_count += 1
        offer.title, offer.price, offer.url, offer.image = p.title, p.price, p.url, p.image
        offer.available, offer.kind, offer.end_date, offer.last_seen_at = p.available, p.kind, p.end_date, now
        offer.orig_price, offer.orig_currency, offer.orig_label = p.orig_price, p.orig_currency, p.orig_label
        offer.max_price, offer.category_id = job.max_price, job.category_id
        session.add(offer)
        session.flush()
        last = session.exec(select(NotificationSent).where(NotificationSent.offer_id == offer.id)
                            .order_by(NotificationSent.id.desc())).first()
        if last is not None and not p.price < last.price - 0.005:
            continue  # déjà notifiée à ce prix (ou moins cher) : on ne renvoie pas
        if key in by_key:
            by_key[key][1].append((offer, p.price))  # même produit via une autre source : une seule ligne
            continue
        entry = Entry(wish=job.label, wish_max=job.max_price, site=site.name, title=p.title, price=p.price, url=p.url,
                      kind=p.kind, end_date=p.end_date, orig_price=p.orig_price, orig_currency=p.orig_currency,
                      orig_label=p.orig_label, prev_price=last.price if last else None)
        by_key[key] = (entry, [(offer, p.price)])
    session.commit()
    entries = [e for e, _ in by_key.values()]
    to_mark = [x for _, offers in by_key.values() for x in offers]
    return entries, to_mark, new_count


# ------------------------------------------------------------------ scan complet
async def run_scan(trigger: str = "manual", http_client: httpx.AsyncClient | None = None) -> int | None:
    """Exécute un scan. Retourne l'id du ScanLog, ou None si un scan est déjà en cours."""
    if _lock.locked():
        return None
    async with _lock:
        with Session(engine) as db:
            log_row = ScanLog(trigger=trigger)
            db.add(log_row)
            db.commit()
            db.refresh(log_row)
            log_id = log_row.id
            sites = {s.id: s for s in db.exec(select(Site).where(Site.active == True)).all()}  # noqa: E712
            jobs = build_jobs(db)
            token, chat = st.get(db, "telegram_token"), st.get(db, "telegram_chat_id")
            notify_empty = st.get_bool(db, "notify_empty")
            margin = st.get_float(db, "amazon_margin_pct")
            reports: dict[int, SiteReport] = {}
            runnable: dict[int, list[Job]] = {}
            amazon_ctx = None
            for sid, js in jobs.items():
                site = sites[sid]
                if not js:
                    continue
                if site.parser == "amazon":
                    if not amazon.is_configured():
                        reports[sid] = SiteReport(site.name, "skipped", error="identifiants Amazon manquants")
                        continue
                    try:
                        amazon_ctx = {"rate": await fx.eur_to_chf(db), "margin": margin}
                    except RuntimeError as e:
                        reports[sid] = SiteReport(site.name, "error", error=str(e))
                        continue
                if trigger == "scheduled" and site.cooldown_until and site.cooldown_until > utcnow():
                    reports[sid] = SiteReport(site.name, "skipped", error=f"en erreur : nouvel essai après {site.cooldown_until:%H:%M} UTC")
                    continue
                runnable[sid] = js

            # un site = une tâche (séquentielle) ; des sites différents tournent en parallèle
            results = await asyncio.gather(*[scan_site(sites[sid], js, amazon_ctx) for sid, js in runnable.items()])
            matches: list[tuple[Job, Product, Site]] = []
            for sid, (rep, found) in zip(runnable, results):
                reports[sid] = rep
                matches += [(j, p, sites[sid]) for j, p in found]
                blocked = bool(rep.error and any(w in rep.error for w in ("HTTP 403", "HTTP 429", "captcha", "anti-robot", "accès refusé")))
                update_site_state(db, sites[sid], rep, blocked)
            db.commit()

            entries, to_mark, new_count = record_matches(db, matches)
            tg_status, notified = "aucune nouvelle offre", 0
            if entries or notify_empty:
                if not (token and chat):
                    tg_status = "non configuré : offres conservées, envoyées dès que Telegram est configuré"
                else:
                    try:
                        msgs = build_messages(entries) or ["😴 Rien de nouveau pour ce scan."]
                        await send_all(token, chat, msgs, http_client)
                        for offer, price in to_mark:
                            db.add(NotificationSent(offer_id=offer.id, price=price))
                        db.commit()
                        notified = len(entries)
                        tg_status = f"{len(entries)} offre(s) envoyée(s) en {len(msgs)} message(s)" if entries else "message « rien de nouveau » envoyé"
                    except TelegramError as e:
                        tg_status = f"ERREUR Telegram : {e}"
                        log.error(tg_status)

            statuses = [r.status for r in reports.values() if r.status != "skipped"]
            row = db.get(ScanLog, log_id)
            row.finished_at = utcnow()
            row.new_offers = new_count
            row.notified = notified
            row.status = ("error" if statuses and all(s == "error" for s in statuses)
                          else "partial" if "error" in statuses or tg_status.startswith("ERREUR") else "ok")
            row.details = json.dumps({"sites": [asdict(r) for r in reports.values()], "telegram": tg_status}, ensure_ascii=False)
            db.add(row)
            db.commit()
            return log_id


def start_background_scan(trigger: str = "manual") -> bool:
    """Lance un scan sans bloquer la requête web. False si un scan est déjà en cours."""
    if _lock.locked():
        return False
    t = asyncio.get_running_loop().create_task(run_scan(trigger))
    _tasks.add(t)
    t.add_done_callback(_tasks.discard)
    return True


# ------------------------------------------------------------------ « Tester ce site »
async def test_site(session: Session, site: Site, query: str, limit: int = 5) -> list[Product]:
    """Recherche d'exemple : retourne les `limit` premiers résultats parsés (sans filtre de prix)."""
    if site.parser == "amazon":
        if not amazon.is_configured():
            raise ScraperError("Amazon : identifiants manquants")
        rate = await fx.eur_to_chf(session)
        src = amazon.AmazonSource(rate, st.get_float(session, "amazon_margin_pct"))
        return (await src.search(query))[:limit]
    if not site.search_url_template:
        raise ScraperError("Aucune URL de recherche configurée pour ce site")
    ss = SiteSession(site.name)
    try:
        products = await fetch_products(PARSERS[site.parser](), ss, build_search_url(site.search_url_template, query))
    finally:
        await ss.aclose()
    return products[:limit]
