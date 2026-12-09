from .generic import CascadeScraper


class MediaMarktScraper(CascadeScraper):
    parser_name = "mediamarkt"
    # ex. /fr/product/_sony-playstation-5-1234567.html
    link_re = r"/(?:[a-z]{2}/)?product/[^?#]*\d{5,}\.html"
