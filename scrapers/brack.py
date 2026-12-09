from .generic import CascadeScraper


class BrackScraper(CascadeScraper):
    parser_name = "brack"
    # ex. /fr/sony-playstation-5-slim-1234567 ou /sony-playstation-5-1234567
    link_re = r"^(?:https://www\.brack\.ch)?/(?:[a-z]{2}/)?[a-z0-9\-]+-\d{5,}(?:[/?#].*)?$"
