from datetime import date

from .llm import chat_structured
from .schemas import LlmExtraction

SYSTEM = """You extract bank transactions from OCR text of a banking screenshot (Swiss or German online banking or banking app; text may be German, French, Italian or English).

The input is a list of visual rows, one per line, formatted `R<id>: cell | cell | ...`.
A single transaction often spans several rows (e.g. name on one row, purpose on the next, amount right-aligned).

Rules:
- Return every booked transaction that is visible, in top-to-bottom order. Include all row ids it uses.
- Copy date_raw and amount_raw EXACTLY as printed (do not reformat numbers or dates, keep minus signs, S/H markers, currency).
- If a date header (e.g. "Gestern", "Mi., 12. November") applies to several transactions below it, use it as date_raw for each.
- Ignore account balances (Kontostand, Saldo, verfügbar), headers, buttons, navigation, ads, the phone status bar, and pending/vorgemerkt totals.
- For bank statements (PDF) also ignore: Saldovortrag / Anfangssaldo / Schlusssaldo, Übertrag / carry-over lines at page breaks, page and column totals (Total, Summe, Umsatztotal), "Seite x von y", addresses and legal footers.
- If both a booking date and a value date (Valuta) are shown, use the booking date.
- counterparty is the merchant/person; purpose is the remaining booking text (Verwendungszweck, Buchungstext, card info).
- is_debit: true for outgoing money (Lastschrift, Kartenzahlung, Überweisung an, negative amount), false for incoming (Gutschrift, Gehalt, positive amount), null if not determinable.
- currency: use {currency} unless another currency is clearly written as a code; OCR sometimes misreads symbols like €.
- Do not invent transactions. If nothing is visible, return an empty list."""


def build_prompt(layout_text: str, today: date, hints: str | None, currency: str) -> str:
    parts = [f"Today is {today.isoformat()}. The account currency is {currency}."]
    if hints:
        parts.append(f"Notes about this bank's layout: {hints}")
    parts.append("OCR rows:\n" + layout_text)
    return "\n\n".join(parts)


async def extract_transactions(
    layout_text: str, today: date, hints: str | None = None, currency: str = "CHF"
) -> LlmExtraction:
    return await chat_structured(
        LlmExtraction, SYSTEM.replace("{currency}", currency), build_prompt(layout_text, today, hints, currency)
    )
