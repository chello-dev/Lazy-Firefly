"""Counterparty matching, learned rules, transfer detection and LLM categorisation."""

import re
from dataclasses import dataclass

from pydantic import BaseModel
from rapidfuzz import fuzz, process

from .dedupe import normalise_text
from .llm import LlmError, chat_structured


@dataclass
class RuleMatch:
    counterparty_account_id: str | None
    counterparty_name: str | None
    category: str | None
    budget_id: str | None
    rule_id: int


def match_rule(counterparty: str, rules: list) -> RuleMatch | None:
    """Longest matching pattern wins (patterns are normalised counterparty substrings)."""
    tokens = set(normalise_text(counterparty).split())
    candidates = [r for r in rules if r.pattern and set(r.pattern.split()) <= tokens]
    if not candidates:
        return None
    rule = max(candidates, key=lambda r: len(r.pattern))
    return RuleMatch(rule.counterparty_account_id, rule.counterparty_name, rule.category, rule.budget_id, rule.id)


def rule_pattern(counterparty: str) -> str:
    """Derive a reusable pattern: drop card numbers, dates, store numbers and city suffixes."""
    text = normalise_text(counterparty)
    text = re.sub(r"\b\d[\d ]*\b", " ", text)
    words = text.split()
    return " ".join(words[:3]).strip()


def match_account(name: str, accounts: list[dict], threshold: int = 85) -> dict | None:
    if not name or not accounts:
        return None
    choices = {a["id"]: normalise_text(a["name"]) for a in accounts}
    hit = process.extractOne(normalise_text(name), choices, scorer=fuzz.token_set_ratio, score_cutoff=threshold)
    if not hit:
        return None
    return next(a for a in accounts if a["id"] == hit[2])


def detect_transfer(text: str, own_accounts: list[dict], current_account_id: str | None) -> dict | None:
    """An own asset account is mentioned by IBAN or (closely) by name → transfer."""
    compact = re.sub(r"\s", "", text).upper()
    for acc in own_accounts:
        if acc["id"] == current_account_id:
            continue
        iban = (acc.get("iban") or "").replace(" ", "").upper()
        if iban and iban in compact:
            return acc
    others = [a for a in own_accounts if a["id"] != current_account_id]
    return match_account(text, others, threshold=95)


@dataclass
class CategoriseItem:
    id: int
    counterparty: str
    purpose: str
    amount: str
    allow_budget: bool = True


CATEGORISE_CHUNK = 15


async def categorise_many(
    items: list[CategoriseItem], categories: list[str], budgets: list[str]
) -> dict[int, tuple[str | None, str | None]]:
    """Pick a category/budget for many transactions, CATEGORISE_CHUNK per LLM call (enum-constrained)."""
    if not items or (not categories and not budgets):
        return {}
    results: dict[int, tuple[str | None, str | None]] = {}
    for start in range(0, len(items), CATEGORISE_CHUNK):
        chunk = items[start : start + CATEGORISE_CHUNK]
        results.update(await _categorise_chunk(chunk, categories, budgets))
    return results


async def _categorise_chunk(
    chunk: list[CategoriseItem], categories: list[str], budgets: list[str]
) -> dict[int, tuple[str | None, str | None]]:
    def choice(values: list[str]) -> dict:
        return {"anyOf": [{"enum": values}, {"type": "null"}]} if values else {"type": "null"}

    # A short reason before the choice noticeably improves picks with constrained decoding.
    schema = {
        "type": "object",
        "properties": {
            "items": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "integer"},
                        "reason": {"type": "string", "maxLength": 120},
                        "category": choice(categories),
                        "budget": choice(budgets),
                    },
                    "required": ["id", "reason", "category", "budget"],
                },
            }
        },
        "required": ["items"],
    }

    class Item(BaseModel):
        id: int
        reason: str = ""
        category: str | None = None
        budget: str | None = None

    class Out(BaseModel):
        items: list[Item]

    lines = []
    for item in chunk:
        direction = "outgoing" if item.amount.startswith("-") else "incoming"
        budget_note = "" if item.allow_budget else " [no budget]"
        lines.append(f"{item.id} | {item.counterparty} | {item.purpose} | {item.amount} ({direction}){budget_note}")
    try:
        out = await chat_structured(
            Out,
            "You assign personal-finance categories and budgets to Swiss and German bank transactions. "
            "For every transaction, return its id, a very short reason (what kind of merchant/payment it is), "
            "and the best category and budget from the allowed values. Use null if nothing fits well. "
            "Income categories only fit incoming money. Rows marked [no budget] get budget null.",
            f"Allowed categories: {', '.join(categories) or '(none)'}\n"
            f"Allowed budgets: {', '.join(budgets) or '(none)'}\n\n"
            "Transactions (id | counterparty | purpose | amount):\n" + "\n".join(lines),
            json_schema=schema,
        )
    except LlmError:
        return {}
    allowed = {item.id: item for item in chunk}
    results = {}
    for r in out.items:
        if r.id not in allowed:
            continue
        category = r.category if r.category in categories else None
        budget = r.budget if r.budget in budgets and allowed[r.id].allow_budget else None
        results[r.id] = (category, budget)
    return results


async def categorise(
    counterparty: str, purpose: str, amount: str, categories: list[str], budgets: list[str]
) -> tuple[str | None, str | None]:
    """Single-transaction convenience wrapper around categorise_many."""
    result = await categorise_many([CategoriseItem(0, counterparty, purpose, amount)], categories, budgets)
    return result.get(0, (None, None))


def detect_profile(text: str, profiles: list) -> object | None:
    compact = re.sub(r"\s", "", text).upper()
    lower = text.lower()
    for p in profiles:
        if p.iban_fragment and re.sub(r"\s", "", p.iban_fragment).upper() in compact:
            return p
    for p in profiles:
        keywords = [k.strip().lower() for k in p.keywords.split(",") if k.strip()]
        if any(k in lower for k in keywords):
            return p
    return None
