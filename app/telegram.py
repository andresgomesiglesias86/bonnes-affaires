"""Notifications Telegram : API Bot via httpx, un récapitulatif par scan, découpage à 4096 caractères."""
from __future__ import annotations

import asyncio
import html
from dataclasses import dataclass
from datetime import datetime, timezone

import httpx

from . import config
from .matching import fmt_chf

LIMIT = 4096
API = "https://api.telegram.org"


class TelegramError(Exception):
    pass


@dataclass
class Entry:
    wish: str  # libellé du groupe (mot-clé de l'envie ou libellé du lien de recherche)
    wish_max: float | None
    site: str
    title: str
    price: float
    url: str
    kind: str = "buy_now"
    end_date: datetime | None = None  # UTC naïf
    orig_price: float | None = None
    orig_currency: str | None = None
    orig_label: str | None = None
    prev_price: float | None = None  # prix lors de la dernière notification (baisse)


def _esc(s: str) -> str:
    return html.escape(s, quote=True)


_SYMBOL = {"EUR": "€", "CHF": "CHF"}


def format_entry(e: Entry) -> str:
    title = e.title if len(e.title) <= 110 else e.title[:107] + "…"
    price = f"<b>{fmt_chf(e.price)} CHF</b>"
    if e.orig_price is not None:
        sym = _SYMBOL.get(e.orig_currency or "", e.orig_currency or "")
        price += f" (≈ {e.orig_price:,.0f} {sym} sur {_esc(e.orig_label or '')})".replace(",", "'")
    parts = [f'• <a href="{_esc(e.url)}">{_esc(title)}</a>', price]
    if e.wish_max is not None:
        parts.append(f"max {fmt_chf(e.wish_max)} CHF")
    parts.append(_esc(e.site))
    line = " — ".join(parts[:2]) + " · " + " · ".join(parts[2:])
    extra = []
    if e.prev_price is not None:
        extra.append(f"↘ baisse (avant {fmt_chf(e.prev_price)} CHF)")
    if e.kind == "auction":
        end = ""
        if e.end_date:
            from zoneinfo import ZoneInfo
            end = ", fin " + e.end_date.replace(tzinfo=timezone.utc).astimezone(ZoneInfo("Europe/Zurich")).strftime("%d.%m %H:%M")
        extra.append(f"🔨 enchère (prix actuel){end}")
    return line + ("\n   " + " · ".join(extra) if extra else "")


def build_messages(entries: list[Entry], limit: int = LIMIT) -> list[str]:
    """Un récapitulatif groupé par envie puis par site ; coupé proprement si > limit."""
    if not entries:
        return []
    groups: dict[str, dict[str, list[Entry]]] = {}
    for e in entries:
        groups.setdefault(e.wish, {}).setdefault(e.site, []).append(e)
    n = len(entries)
    head = f"🛒 <b>{n} bonne{'s' if n > 1 else ''} affaire{'s' if n > 1 else ''}</b>"
    messages: list[str] = []
    cur = head

    def push(block: str, headers: list[str]) -> None:
        nonlocal cur
        if len(cur) + 1 + len(block) > limit and cur.strip() and cur != head:
            messages.append(cur)
            cur = "".join(h + "\n" for h in headers).rstrip("\n") if headers else ""
            cur = (cur + "\n" + block) if cur else block
        else:
            cur = cur + "\n" + block

    for wish, sites in groups.items():
        mx = next((e.wish_max for ents in sites.values() for e in ents if e.wish_max is not None), None)
        wh = f"\n🎯 <b>{_esc(wish)}</b>" + (f" (max {fmt_chf(mx)} CHF)" if mx is not None else "")
        first_site = True
        for site, ents in sites.items():
            sh = f"<i>{_esc(site)}</i>"
            for i, e in enumerate(ents):
                block = format_entry(e)
                headers = [wh.strip("\n"), sh]
                if i == 0:
                    block = (wh + "\n" if first_site else "") + sh + "\n" + block
                    first_site = False
                push(block, headers)
    messages.append(cur)
    total = len(messages)
    if total > 1:
        messages = [m + f"\n\n<i>({i}/{total})</i>" for i, m in enumerate(messages, 1)]
    return messages


async def send_message(token: str, chat_id: str, text: str, client: httpx.AsyncClient | None = None) -> None:
    if not token or not chat_id:
        raise TelegramError("Token ou chat_id Telegram manquant")
    own = client is None
    client = client or httpx.AsyncClient(timeout=20)
    try:
        for attempt in range(2):
            try:
                r = await client.post(f"{API}/bot{token}/sendMessage", json={
                    "chat_id": chat_id, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True})
            except httpx.HTTPError as e:
                raise TelegramError(f"Réseau : {type(e).__name__}") from e  # n'inclut pas l'URL (contient le token)
            if r.status_code == 429 and attempt == 0:
                wait = r.json().get("parameters", {}).get("retry_after", 2)
                await asyncio.sleep(min(float(wait), 30))
                continue
            if r.status_code != 200:
                try:
                    desc = r.json().get("description", r.text[:200])
                except ValueError:
                    desc = r.text[:200]
                raise TelegramError(f"Telegram {r.status_code} : {desc}")
            return
    finally:
        if own:
            await client.aclose()


async def send_all(token: str, chat_id: str, messages: list[str], client: httpx.AsyncClient | None = None) -> None:
    for m in messages:
        await send_message(token, chat_id, m, client)
