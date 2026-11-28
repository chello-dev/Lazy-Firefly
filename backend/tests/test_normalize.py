from datetime import date
from decimal import Decimal

import pytest

from app.pipeline.normalize import ParseError, parse_amount, parse_date


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("-1.234,56 €", "-1234.56"),
        ("−1.234,56 €", "-1234.56"),
        ("1.234,56-", "-1234.56"),
        ("+ 12,00", "12.00"),
        ("12,00 €", "12.00"),
        ("EUR -5,00", "-5.00"),
        ("-5,00 EUR", "-5.00"),
        ("12,00 S", "-12.00"),
        ("12,00 H", "12.00"),
        ("1.234", "1234"),
        ("1,234.56", "1234.56"),
        ("-0,99 €", "-0.99"),
        ("2.500.000,00", "2500000.00"),
        ("12.5", "12.5"),
        ("(45,10)", "-45.10"),
        ("– 3,50 €", "-3.50"),
        ("1 234,56", "1234.56"),
        ("3.250,00 ₴", "3250.00"),
        ("CHF 1'234.50", "1234.50"),
        ("CHF -1’234.50", "-1234.50"),
        ("-1'234.50 CHF", "-1234.50"),
        ("50.–", "50.00"),
        ("-50.-", "-50.00"),
        ("Fr. 12.50", "12.50"),
        ("SFr. -7.20", "-7.20"),
        ("12'500", "12500"),
    ],
)
def test_parse_amount(raw, expected):
    assert parse_amount(raw) == Decimal(expected)


@pytest.mark.parametrize("raw", ["", "abc", "€", "12,00,00x"])
def test_parse_amount_invalid(raw):
    with pytest.raises(ParseError):
        parse_amount(raw)


REF = date(2026, 11, 27)


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("12.11.2026", date(2026, 11, 12)),
        ("12.11.26", date(2026, 11, 12)),
        ("12.11.", date(2026, 11, 12)),
        ("Heute", date(2026, 11, 27)),
        ("Gestern", date(2026, 11, 26)),
        ("12. Nov", date(2026, 11, 12)),
        ("12. Nov.", date(2026, 11, 12)),
        ("Mi., 12. November 2026", date(2026, 11, 12)),
        ("3. März", date(2026, 3, 3)),
        ("2026-11-12", date(2026, 11, 12)),
        ("Buchung 01.10.", date(2026, 10, 1)),
        ("12 nov. 2026", date(2026, 11, 12)),
        ("3 février", date(2026, 2, 3)),
        ("14 juillet", date(2026, 7, 14)),
        ("5 dicembre 2025", date(2025, 12, 5)),
        ("Hier", date(2026, 11, 26)),
        ("ieri", date(2026, 11, 26)),
    ],
)
def test_parse_date(raw, expected):
    assert parse_date(raw, REF) == expected


def test_year_rollover_in_january():
    ref = date(2027, 1, 3)
    assert parse_date("30.12.", ref) == date(2026, 12, 30)
    assert parse_date("28. Dez", ref) == date(2026, 12, 28)
    assert parse_date("02.01.", ref) == date(2027, 1, 2)


@pytest.mark.parametrize("raw", ["", "foo", "31.02.2026"])
def test_parse_date_invalid(raw):
    with pytest.raises(ParseError):
        parse_date(raw, REF)


def test_pick_currency():
    from app.pipeline.runner import pick_currency

    assert pick_currency("UAH", "3.250,00 ₴", "EUR") == "EUR"
    assert pick_currency("EUR", "CHF 12.50", "CHF") == "CHF"
    assert pick_currency("EUR", "-12,00 EUR", "CHF") == "EUR"
    assert pick_currency("USD", "-12,00 USD", "EUR") == "USD"
    assert pick_currency(None, "1,00", "CHF") == "CHF"
