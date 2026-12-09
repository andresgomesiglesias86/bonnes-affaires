"""Digitec et Galaxus : même plateforme (Galaxus AG), donc un seul parseur."""
from .generic import CascadeScraper


class GalaxusScraper(CascadeScraper):
    parser_name = "galaxus"
    # ex. /fr/s1/product/sony-playstation-5-slim-12345678
    link_re = r"/(?:[a-z]{2}/)?s\d+/product/"
