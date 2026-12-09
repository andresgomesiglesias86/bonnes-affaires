from sqlmodel import Session

from . import config
from .models import Setting

DEFAULTS = {
    "telegram_token": config.TELEGRAM_BOT_TOKEN,
    "telegram_chat_id": config.TELEGRAM_CHAT_ID,
    "scan_times": config.DEFAULT_SCAN_TIMES,
    "notify_empty": "0",
    "amazon_margin_pct": "0",
    "test_query": "ps5",
    "fx_eur_chf": "",
    "fx_updated_at": "",
}


def get(session: Session, key: str) -> str:
    row = session.get(Setting, key)
    if row is not None and row.value != "":
        return row.value
    return DEFAULTS.get(key, "")


def set_(session: Session, key: str, value: str) -> None:
    row = session.get(Setting, key)
    if row is None:
        session.add(Setting(key=key, value=value))
    else:
        row.value = value
        session.add(row)
    session.commit()


def get_bool(session: Session, key: str) -> bool:
    return get(session, key) in ("1", "true", "on", "yes")


def get_float(session: Session, key: str, default: float = 0.0) -> float:
    try:
        return float(get(session, key).replace(",", "."))
    except ValueError:
        return default


def scan_times(session: Session) -> list[str]:
    from .scheduler import parse_times

    return parse_times(get(session, "scan_times")) or parse_times(config.DEFAULT_SCAN_TIMES)
