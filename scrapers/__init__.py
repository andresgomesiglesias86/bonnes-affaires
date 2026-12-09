from .brack import BrackScraper
from .fnac import FnacScraper
from .galaxus import GalaxusScraper
from .interdiscount import InterdiscountScraper
from .mediamarkt import MediaMarktScraper
from .ricardo import RicardoScraper

# clé `Site.parser` -> classe de parseur (Amazon passe par l'API : voir scrapers/amazon.py)
PARSERS = {
    "galaxus": GalaxusScraper,  # Digitec + Galaxus
    "ricardo": RicardoScraper,
    "brack": BrackScraper,
    "interdiscount": InterdiscountScraper,
    "mediamarkt": MediaMarktScraper,
    "fnac": FnacScraper,
}
