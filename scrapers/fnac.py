from .generic import CascadeScraper


class FnacScraper(CascadeScraper):
    parser_name = "fnac"
    # ex. /a12345678/Sony-PlayStation-5-Slim  (ou /mp12345/…)
    link_re = r"/(?:a|mp)\d{5,}/"
