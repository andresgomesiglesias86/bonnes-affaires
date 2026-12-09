"""Correspondance offre ↔ envie, normalisation d'URL, formatage des prix."""
import re
import unicodedata
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

_TOKEN_RE = re.compile(r"[a-z0-9]+")


def normalize(text: str) -> str:
    """Minuscules, sans accents."""
    text = unicodedata.normalize("NFKD", text or "")
    return "".join(c for c in text if not unicodedata.combining(c)).lower()


def tokens(text: str) -> list[str]:
    return _TOKEN_RE.findall(normalize(text))


def split_words(raw: str) -> list[str]:
    """« occasion, coque ; manette » -> ['occasion', 'coque', 'manette'] (groupes de mots autorisés)."""
    return [p.strip() for p in re.split(r"[,;\n]", raw or "") if p.strip()]


def matches_title(title: str, keyword: str, exclude_words: str = "") -> bool:
    """Tous les mots du mot-clé présents (mots entiers, pluriel en « s » toléré), aucun mot exclu présent."""
    title_tokens = tokens(title)
    tset = set(title_tokens)
    kw = tokens(keyword)
    if not kw:
        return False
    for w in kw:
        if w not in tset and (w + "s") not in tset:
            return False
    padded = " " + " ".join(title_tokens)
    for phrase in split_words(exclude_words):
        ptoks = tokens(phrase)
        if not ptoks:
            continue
        # début de mot : « manette » exclut aussi « manettes »
        if (padded + " ").find(" " + " ".join(ptoks)) != -1:
            return False
    return True


_TRACKING = re.compile(r"^(utm_|gclid|fbclid|mc_|ref$|campaign|affil|tag$|sid$)", re.I)


def url_key(url: str) -> str:
    """Clé de déduplication : hôte sans www, chemin sans slash final, sans paramètres de tracking."""
    p = urlsplit(url.strip())
    host = p.netloc.lower().removeprefix("www.")
    path = re.sub(r"/+$", "", p.path) or "/"
    query = sorted((k, v) for k, v in parse_qsl(p.query) if not _TRACKING.match(k))
    return urlunsplit(("", host, path, urlencode(query), ""))[2:]


def price_ok(price: float | None, max_price: float | None) -> bool:
    if price is None or price <= 0:
        return False
    return max_price is None or price <= max_price + 1e-9


def fmt_chf(value: float) -> str:
    """449.0 -> « 449.– » ; 1299.9 -> « 1'299.90 »."""
    whole = int(value)
    cents = round((value - whole) * 100)
    if cents == 100:
        whole, cents = whole + 1, 0
    s = f"{whole:,}".replace(",", "'")
    return f"{s}.–" if cents == 0 else f"{s}.{cents:02d}"
