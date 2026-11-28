from types import SimpleNamespace

from app.pipeline.enrich import detect_profile, detect_transfer, match_account, match_rule, rule_pattern


def rule(id, pattern, **kw):
    return SimpleNamespace(id=id, pattern=pattern, counterparty_account_id=None, counterparty_name=None,
                           category=kw.get("category"), budget_id=None)


def test_rule_pattern_strips_numbers():
    assert rule_pattern("REWE Markt 4711 Berlin Mitte") == "rewe markt berlin"
    assert rule_pattern("EDEKA 1234") == "edeka"


def test_longest_rule_wins():
    rules = [rule(1, "rewe", category="Groceries"), rule(2, "rewe markt berlin", category="Local")]
    assert match_rule("REWE Markt 4711 Berlin", rules).category == "Local"
    assert match_rule("Lidl", rules) is None


def test_match_account_fuzzy():
    accounts = [{"id": "5", "name": "Edeka"}, {"id": "6", "name": "Deutsche Bahn"}]
    assert match_account("EDEKA", accounts)["id"] == "5"
    assert match_account("DB Vertrieb GmbH", accounts) is None


def test_transfer_by_iban():
    own = [{"id": "1", "name": "Giro", "iban": "DE89 3704 0044 0532 0130 00"},
           {"id": "2", "name": "Tagesgeld", "iban": "DE02120300000000202051"}]
    assert detect_transfer("Übertrag DE02 1203 0000 0000 2020 51", own, "1")["id"] == "2"
    assert detect_transfer("Edeka", own, "1") is None


def test_detect_profile():
    p1 = SimpleNamespace(iban_fragment="", keywords="Sparkasse, s-app")
    p2 = SimpleNamespace(iban_fragment="DE02 1203", keywords="")
    assert detect_profile("Willkommen bei der Sparkasse", [p1, p2]) is p1
    assert detect_profile("IBAN DE02120300001", [p1, p2]) is p2
    assert detect_profile("nothing", [p1, p2]) is None
