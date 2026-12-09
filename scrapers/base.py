"""Classe de base commune et sortie normalisée des parseurs."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from urllib.parse import quote, quote_plus, urlsplit

from bs4 import BeautifulSoup


@dataclass
class Product:
    title: str
    price: float | None  # CHF
    url: str  # absolue
    image: str | None = None
    available: bool = True
    kind: str = "buy_now"  # buy_now | auction
    end_date: datetime | None = None  # enchères : fin, UTC naïf
    orig_price: float | None = None  # devise d'origine (Amazon)
    orig_currency: str | None = None
    orig_label: str | None = None
    canonical: str | None = None  # clé de dédup imposée (ex. ASIN)


class ScraperError(Exception):
    """Erreur de récupération/parsing (comptée dans les erreurs du site)."""


class BlockedError(ScraperError):
    """Captcha, 403, 429… : on ne force pas, le site passe « en erreur »."""


def build_search_url(template: str, query: str) -> str:
    """Remplace {query} ; encodage « chemin » si {query} est dans le chemin, « formulaire » sinon."""
    path = urlsplit(template.replace("{query}", "x")).path
    in_path = "{query}" in template.split("?")[0] and "x" in path
    enc = quote(query, safe="") if in_path else quote_plus(query)
    return template.replace("{query}", enc)


class BaseScraper:
    """Un parseur par site : `parse(html, url)` -> liste de Product.

    Ordre de préférence dans les sous-classes : JSON embarqué (JSON-LD, __NEXT_DATA__…)
    puis HTML (cartes produit).
    """

    parser_name = "base"
    # Textes (minuscules) indiquant une recherche légitimement vide : pas de repli navigateur
    empty_markers: tuple[str, ...] = (
        "aucun résultat", "aucun produit", "0 résultat", "pas de résultat",
        "keine ergebnisse", "no results",
    )

    def parse(self, html: str, url: str) -> list[Product]:  # pragma: no cover
        raise NotImplementedError

    def is_empty_result(self, html: str) -> bool:
        low = html.lower()
        return any(m in low for m in self.empty_markers)

    @staticmethod
    def soup(html: str) -> BeautifulSoup:
        return BeautifulSoup(html, "lxml")
