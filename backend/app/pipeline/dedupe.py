"""Duplicate detection against Firefly and within/between screenshots."""

import hashlib
import re
from datetime import date, timedelta
from decimal import Decimal

from rapidfuzz import fuzz


def normalise_text(text: str) -> str:
    return re.sub(r"[^a-z0-9äöüß ]", "", re.sub(r"\s+", " ", text.lower())).strip()


def fingerprint(account_id: str, day: date | None, amount: Decimal | None, counterparty: str) -> str:
    key = f"{account_id}|{day}|{amount}|{normalise_text(counterparty)[:40]}"
    return hashlib.sha256(key.encode()).hexdigest()[:24]


def find_firefly_duplicate(
    day: date | None,
    amount: Decimal | None,
    text: str,
    existing: list[dict],
    date_window: int = 3,
    min_similarity: int = 60,
) -> str | None:
    """Return the Firefly group id of a likely duplicate (same absolute amount, close date, similar text)."""
    if day is None or amount is None:
        return None
    needle = normalise_text(text)
    best: tuple[float, str] | None = None
    for split in existing:
        if Decimal(split["amount"]).copy_abs() != amount.copy_abs():
            continue
        delta = abs((date.fromisoformat(split["date"]) - day).days)
        if delta > date_window:
            continue
        fields = [normalise_text(split[k]) for k in ("description", "source_name", "destination_name")]
        similarity = max((fuzz.token_set_ratio(needle, f) for f in fields if f and needle), default=0)
        # Same amount on the same day is strong evidence even if the text differs (bank vs. Firefly naming).
        score = similarity + (40 if delta == 0 else 20 - delta * 5)
        if similarity >= min_similarity or (delta == 0 and similarity >= 30):
            if best is None or score > best[0]:
                best = (score, split["group_id"])
    return best[1] if best else None


def date_range(days: list[date], padding: int = 3) -> tuple[date, date] | None:
    if not days:
        return None
    return min(days) - timedelta(days=padding), max(days) + timedelta(days=padding)
