"""Deterministic parsing of Swiss/German amounts and dates. The LLM never does this."""

import re
import unicodedata
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

MONTHS = {
    "jan": 1, "januar": 1, "feb": 2, "februar": 2, "mär": 3, "mrz": 3, "märz": 3, "maerz": 3,
    "mar": 3, "apr": 4, "april": 4, "mai": 5, "may": 5, "jun": 6, "juni": 6, "jul": 7, "juli": 7,
    "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9, "okt": 10, "oct": 10,
    "oktober": 10, "nov": 11, "november": 11, "dez": 12, "dec": 12, "dezember": 12,
    # French
    "janv": 1, "janvier": 1, "fév": 2, "févr": 2, "février": 2, "mars": 3, "avr": 4, "avril": 4,
    "juin": 6, "juil": 7, "juillet": 7, "aoû": 8, "août": 8, "déc": 12, "décembre": 12,
    # Italian
    "gen": 1, "gennaio": 1, "febbraio": 2, "marzo": 3, "aprile": 4, "mag": 5, "maggio": 5,
    "giu": 6, "giugno": 6, "lug": 7, "luglio": 7, "ago": 8, "agosto": 8, "set": 9, "settembre": 9,
    "ott": 10, "ottobre": 10, "novembre": 11, "dic": 12, "dicembre": 12,
}
RELATIVE = {
    "heute": 0, "today": 0, "aujourd'hui": 0, "oggi": 0,
    "gestern": 1, "yesterday": 1, "hier": 1, "ieri": 1, "vorgestern": 2,
}
APOSTROPHES = "'’ʼ´`"
MINUS_CHARS = "-−–—"


class ParseError(ValueError):
    pass


def parse_amount(raw: str) -> Decimal:
    """Parse amounts like "CHF -1'234.50", '50.–', '-1.234,56 €', '1.234,56-', '+ 12,00', '12,00 S'."""
    s = raw.strip().replace("\u00a0", " ")
    negative = False
    # Soll/Haben suffixes used by some German banks.
    if m := re.search(r"\s([SH])$", s):
        negative = m[1] == "S"
        s = s[: m.start()]
    # Drop currency codes and any currency symbol (OCR sometimes reads € as ₴, ₹, ...).
    s = re.sub(r"EUR|USD|CHF|GBP|S?Fr\.?", "", s, flags=re.IGNORECASE)
    s = "".join(c for c in s if unicodedata.category(c) != "Sc" and c not in APOSTROPHES).replace(" ", "")
    # Swiss round amounts: "50.–" / "50.-" means 50.00 (not a trailing minus).
    s = re.sub(r"([.,])[-−–—]+$", r"\g<1>00", s)
    if s.startswith("(") and s.endswith(")"):
        negative, s = True, s[1:-1]
    if s and s[0] in MINUS_CHARS:
        negative, s = True, s[1:]
    elif s and s[-1] in MINUS_CHARS:
        negative, s = True, s[:-1]
    s = s.lstrip("+")
    if not re.fullmatch(r"\d[\d.,]*", s):
        raise ParseError(f"not an amount: {raw!r}")

    comma, dot = s.rfind(","), s.rfind(".")
    if comma >= 0 and dot >= 0:
        decimal_sep = "," if comma > dot else "."
    elif comma >= 0:
        decimal_sep = "," if len(s) - comma - 1 in (1, 2) else None
    elif dot >= 0:
        # "1.234" is a (German) thousands separator; "12.5" / "12.50" a decimal point (Swiss/English).
        decimal_sep = None if len(s) - dot - 1 == 3 else "."
    else:
        decimal_sep = None
    thousands_sep = {",": ".", ".": ","}.get(decimal_sep) if decimal_sep else None
    if decimal_sep is None:
        number = s.replace(".", "").replace(",", "")
    else:
        number = s.replace(thousands_sep, "").replace(decimal_sep, ".")
    try:
        value = Decimal(number)
    except InvalidOperation as exc:
        raise ParseError(f"not an amount: {raw!r}") from exc
    return -value if negative else value


def _infer_year(month: int, day: int, reference: date) -> int:
    """Pick the year that puts the date closest to (and not far after) the reference date."""
    candidate = date(reference.year, month, day)
    if candidate > reference + timedelta(days=7):
        return reference.year - 1
    return reference.year


def parse_date(raw: str, reference: date) -> date:
    """Parse '12.11.2026', '12.11.26', '12.11.', 'Gestern', '12. Nov', 'Mi., 12. November 2026', '2026-11-12'."""
    s = raw.strip().lower().rstrip(",")
    if not s:
        raise ParseError("empty date")
    for word, offset in RELATIVE.items():
        if re.search(rf"\b{word}\b", s):
            return reference - timedelta(days=offset)

    if m := re.search(r"(\d{4})-(\d{1,2})-(\d{1,2})", s):
        return date(int(m[1]), int(m[2]), int(m[3]))

    if m := re.search(r"(\d{1,2})\.(\d{1,2})\.(\d{2,4})?", s):
        day, month = int(m[1]), int(m[2])
        if m[3]:
            year = int(m[3])
            year += 2000 if year < 100 else 0
        else:
            year = _infer_year(month, day, reference)
        return _safe_date(year, month, day, raw)

    if m := re.search(r"(\d{1,2})\.?\s*([^\W\d_]+)\.?\s*(\d{4})?", s):
        month = MONTHS.get(m[2]) or MONTHS.get(m[2][:4]) or MONTHS.get(m[2][:3])
        if month:
            day = int(m[1])
            year = int(m[3]) if m[3] else _infer_year(month, day, reference)
            return _safe_date(year, month, day, raw)

    raise ParseError(f"not a date: {raw!r}")


def _safe_date(year: int, month: int, day: int, raw: str) -> date:
    try:
        return date(year, month, day)
    except ValueError as exc:
        raise ParseError(f"invalid date: {raw!r}") from exc
