from .generic import CascadeScraper


class InterdiscountScraper(CascadeScraper):
    parser_name = "interdiscount"
    # ex. /fr/product/sony-playstation-5-slim-p0000123456 (ancien format : /fr/p/…)
    link_re = r"/(?:[a-z]{2}/)?(?:product|p)/[a-z0-9\-_]+"
