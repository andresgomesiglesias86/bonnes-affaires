from app.matching import fmt_chf, matches_title, price_ok, url_key


def test_all_words_required_case_and_accents():
    assert matches_title("Sony PlayStation 5 Slim Édition Digitale", "playstation 5 edition")
    assert not matches_title("Sony PlayStation 4", "playstation 5")


def test_whole_tokens_only():
    assert not matches_title("Samsung Galaxy S150", "s15")
    assert matches_title("Manettes PS5 x2", "manette ps5")  # pluriel toléré
    assert matches_title("Console PS5 Slim", "ps5")


def test_excluded_words():
    assert not matches_title("Coque transparente pour PS5", "ps5", "occasion, coque, manette")
    assert not matches_title("Manettes DualSense PS5", "ps5", "manette")  # préfixe de mot
    assert not matches_title("PS5 d'occasion", "ps5", "Occasion")  # accents/casse
    assert matches_title("PS5 neuve", "ps5", "occasion, coque")
    assert not matches_title("Pack de jeux PS5", "ps5", "pack de jeux")  # groupe de mots


def test_empty_keyword_never_matches():
    assert not matches_title("n'importe quoi", "  ")


def test_price_ok():
    assert price_ok(449.0, 449.0)
    assert not price_ok(449.01, 449.0)
    assert not price_ok(0, 100) and not price_ok(None, 100)
    assert price_ok(10, None)


def test_url_key_dedup():
    a = url_key("https://www.digitec.ch/fr/s1/product/ps5-123/?utm_source=x&ref=1#top")
    b = url_key("https://digitec.ch/fr/s1/product/ps5-123")
    assert a == b
    assert url_key("https://shop.ch/p?id=2") != url_key("https://shop.ch/p?id=3")


def test_fmt_chf():
    assert fmt_chf(449) == "449.–"
    assert fmt_chf(1299.9) == "1'299.90"
    assert fmt_chf(9.995) in ("10.–", "9.99", "10.00")
