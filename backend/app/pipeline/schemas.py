"""Structured-output schemas sent to Ollama as JSON Schema."""

from pydantic import BaseModel, Field


class LlmTransaction(BaseModel):
    row_ids: list[int] = Field(description="Ids (the number after R) of all rows that belong to this transaction")
    date_raw: str = Field(description="Booking date exactly as shown, e.g. '12.11.', 'Gestern', '12. Nov 2026'")
    amount_raw: str = Field(description="Amount exactly as shown, including sign, minus, S/H marker and currency")
    counterparty: str = Field(description="Payee or payer name (merchant, person, company)")
    purpose: str = Field(description="Verwendungszweck / booking text / description; empty if none")
    currency: str = Field(description="ISO currency code, e.g. CHF or EUR")
    is_debit: bool | None = Field(description="True if money left the account, False if received, null if unclear")


class LlmExtraction(BaseModel):
    bank_name: str | None = Field(description="Bank name if visible")
    account_iban: str | None = Field(description="IBAN of the account the list belongs to, if visible")
    transactions: list[LlmTransaction]


class LlmCategorisation(BaseModel):
    category: str | None
    budget: str | None
