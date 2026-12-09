"""Capture une vraie page de résultats et affiche ce que le parseur en tire.

    python -m tools.capture digitec "ps5"            # HTTP simple
    python -m tools.capture ricardo "ps5" --browser  # via Playwright
Le HTML est enregistré dans tests/fixtures/live/<site>.html (à utiliser pour un test hors ligne).
"""
import argparse
import asyncio
from pathlib import Path

from sqlmodel import Session, select

from app.db import engine, init_db
from app.models import Site
from scrapers import PARSERS, browser
from scrapers.base import build_search_url
from scrapers.http import SiteSession


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("site")
    ap.add_argument("query")
    ap.add_argument("--browser", action="store_true")
    a = ap.parse_args()
    init_db()
    with Session(engine) as s:
        site = s.exec(select(Site).where(Site.key == a.site)).one()
    url = build_search_url(site.search_url_template, a.query)
    print("URL :", url)
    if a.browser:
        html = await browser.render(url)
    else:
        ss = SiteSession(site.name)
        html = await ss.get(url)
        await ss.aclose()
    out = Path("tests/fixtures/live")
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{a.site}.html").write_text(html, encoding="utf-8")
    products = PARSERS[site.parser]().parse(html, url)
    print(f"{len(html)} octets enregistrés, {len(products)} produit(s) parsé(s)")
    for p in products[:10]:
        print(f" - {p.price} CHF | {p.kind} | {p.title[:70]} | {p.url}")


asyncio.run(main())
