from datetime import datetime, timezone
from typing import Optional

from pydantic import NaiveDatetime
from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    """Date UTC naïve (SQLite). L'affichage convertit en Europe/Zurich."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Category(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    name: str = Field(unique=True, index=True)


class Site(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    key: str = Field(unique=True, index=True)
    name: str
    base_url: str
    search_url_template: str = ""
    parser: str
    active: bool = True
    status: str = "ok"  # ok | error
    consecutive_errors: int = 0
    last_error: Optional[str] = None
    last_ok_at: Optional[NaiveDatetime] = None
    cooldown_until: Optional[NaiveDatetime] = None


class WishItem(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    keyword: str
    category_id: Optional[int] = Field(default=None, foreign_key="category.id")
    max_price: float
    exclude_words: str = ""
    active: bool = True
    site_ids: str = ""  # ids séparés par des virgules ; vide = tous les sites
    created_at: NaiveDatetime = Field(default_factory=utcnow)


class SearchLink(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    label: str = ""
    url: str
    site_id: int = Field(foreign_key="site.id")
    category_id: Optional[int] = Field(default=None, foreign_key="category.id")
    max_price: Optional[float] = None  # vide = toutes les offres de la page
    active: bool = True


class Offer(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    title: str
    price: float  # CHF
    url: str
    url_key: str = Field(index=True)
    site_id: int = Field(foreign_key="site.id", index=True)
    image: Optional[str] = None
    available: bool = True
    kind: str = "buy_now"  # buy_now | auction
    end_date: Optional[NaiveDatetime] = None  # UTC naïf (enchères)
    orig_price: Optional[float] = None  # prix d'origine si devise étrangère
    orig_currency: Optional[str] = None
    orig_label: Optional[str] = None  # ex. « amazon.de »
    detected_at: NaiveDatetime = Field(default_factory=utcnow, index=True)
    last_seen_at: NaiveDatetime = Field(default_factory=utcnow)
    wish_item_id: Optional[int] = Field(default=None, foreign_key="wishitem.id", index=True)
    search_link_id: Optional[int] = Field(default=None, foreign_key="searchlink.id")
    max_price: Optional[float] = None
    category_id: Optional[int] = Field(default=None, foreign_key="category.id")


class NotificationSent(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    offer_id: int = Field(foreign_key="offer.id", index=True)
    price: float
    sent_at: NaiveDatetime = Field(default_factory=utcnow)


class ScanLog(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    started_at: NaiveDatetime = Field(default_factory=utcnow, index=True)
    finished_at: Optional[NaiveDatetime] = None
    trigger: str = "manual"  # manual | scheduled
    status: str = "running"  # running | ok | partial | error
    new_offers: int = 0
    notified: int = 0
    details: str = "{}"  # JSON : {"sites": [...], "telegram": "..."}


class Setting(SQLModel, table=True):
    key: str = Field(primary_key=True)
    value: str = ""
