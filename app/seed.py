"""Données initiales : sites suisses préconfigurés + catégories d'exemple."""
from sqlmodel import Session, select

from .models import Category, Site

SITES = [
    # key, nom, URL de base, modèle de recherche, parseur
    ("digitec", "Digitec", "https://www.digitec.ch", "https://www.digitec.ch/fr/search?q={query}", "galaxus"),
    ("galaxus", "Galaxus", "https://www.galaxus.ch", "https://www.galaxus.ch/fr/search?q={query}", "galaxus"),
    ("ricardo", "Ricardo", "https://www.ricardo.ch", "https://www.ricardo.ch/fr/s/{query}", "ricardo"),
    ("brack", "Brack", "https://www.brack.ch", "https://www.brack.ch/search?query={query}", "brack"),
    ("interdiscount", "Interdiscount", "https://www.interdiscount.ch", "https://www.interdiscount.ch/fr/search?search={query}", "interdiscount"),
    ("mediamarkt", "MediaMarkt", "https://www.mediamarkt.ch", "https://www.mediamarkt.ch/fr/search.html?query={query}", "mediamarkt"),
    ("fnac", "Fnac Suisse", "https://www.fnac.ch", "https://www.fnac.ch/SearchResult/ResultList.aspx?Search={query}", "fnac"),
    # Amazon passe par l'API officielle (aucune URL de recherche : pas de scraping)
    ("amazon", "Amazon (API officielle)", "https://www.amazon.de", "", "amazon"),
]

CATEGORIES = ["PS5", "Jeux vidéo", "Smartphones"]


def seed(session: Session) -> None:
    existing = {s.key for s in session.exec(select(Site)).all()}
    for key, name, base, tpl, parser in SITES:
        if key not in existing:
            session.add(Site(key=key, name=name, base_url=base, search_url_template=tpl, parser=parser))
    if not session.exec(select(Category)).first():
        for name in CATEGORIES:
            session.add(Category(name=name))
    session.commit()
