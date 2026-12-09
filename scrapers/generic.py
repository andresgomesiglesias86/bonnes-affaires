"""Parseur à stratégies en cascade, spécialisé par sous-classe (liens produit, clés JSON…)."""
from __future__ import annotations

from urllib.parse import urlsplit

from .base import BaseScraper, Product
from .common import embedded_json, products_from_cards, products_from_json, products_from_json_ld


class CascadeScraper(BaseScraper):
    link_re = r"/product/"
    # Ordre : JSON-LD → JSON embarqué (__NEXT_DATA__…) → cartes HTML
    strategies = ("json_ld", "json", "cards")

    def url_builder(self, d: dict) -> str | None:
        return None

    def postprocess(self, product: Product, text: str, node) -> None:
        pass

    def finalize(self, products: list[Product]) -> list[Product]:
        return products

    def parse(self, html: str, url: str) -> list[Product]:
        parts = urlsplit(url)
        base = f"{parts.scheme}://{parts.netloc}"
        soup = self.soup(html)
        for strat in self.strategies:
            if strat == "json_ld":
                found = products_from_json_ld(soup, base)
            elif strat == "json":
                found = products_from_json(embedded_json(soup), base, self.url_builder)
            else:
                found = products_from_cards(soup, base, self.link_re, self.postprocess)
            if found:
                return self.finalize(found)
        return []
