from datetime import date
from decimal import Decimal

from app.pipeline.dedupe import find_firefly_duplicate, fingerprint

EXISTING = [
    {"group_id": "1", "date": "2026-11-12", "amount": "12.34", "description": "EDEKA SAGT DANKE",
     "source_name": "Girokonto", "destination_name": "Edeka"},
    {"group_id": "2", "date": "2026-11-10", "amount": "49.99", "description": "Amazon",
     "source_name": "Girokonto", "destination_name": "Amazon"},
]


def test_matches_same_amount_close_date_similar_text():
    assert find_firefly_duplicate(date(2026, 11, 13), Decimal("-12.34"), "EDEKA Center 1234", EXISTING) == "1"


def test_same_day_same_amount_with_different_text():
    assert find_firefly_duplicate(date(2026, 11, 10), Decimal("-49.99"), "AMZN Mktp DE", EXISTING) == "2"


def test_no_match_on_amount_mismatch_or_far_date():
    assert find_firefly_duplicate(date(2026, 11, 12), Decimal("-12.35"), "Edeka", EXISTING) is None
    assert find_firefly_duplicate(date(2026, 11, 20), Decimal("-12.34"), "Edeka", EXISTING) is None


def test_fingerprint_stable_and_text_normalised():
    a = fingerprint("1", date(2026, 11, 12), Decimal("-12.34"), "EDEKA  Center")
    b = fingerprint("1", date(2026, 11, 12), Decimal("-12.34"), "edeka center")
    assert a == b
    assert a != fingerprint("2", date(2026, 11, 12), Decimal("-12.34"), "edeka center")
