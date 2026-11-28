import datetime as dt
from datetime import datetime, timezone

from sqlalchemy import JSON, Column
from sqlmodel import Field, SQLModel


def now() -> datetime:
    return datetime.now(timezone.utc)


class BankProfile(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    name: str
    asset_account_id: str
    asset_account_name: str = ""
    currency: str = "CHF"
    keywords: str = ""  # comma-separated, matched case-insensitively against OCR text
    iban_fragment: str = ""
    hints: str = ""  # extra prompt hints for this bank's layout


class Batch(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    created_at: datetime = Field(default_factory=now)
    profile_id: int | None = Field(default=None, foreign_key="bankprofile.id")
    asset_account_id: str | None = None
    status: str = "queued"  # queued | processing | review | done | error
    error: str | None = None


class Image(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    batch_id: int = Field(foreign_key="batch.id", index=True)
    filename: str
    path: str
    width: int = 0
    height: int = 0
    ocr_lines: list = Field(default_factory=list, sa_column=Column(JSON))
    layout_text: str = ""
    detected_bank: str | None = None
    detected_iban: str | None = None
    source_pdf: str | None = None  # set when this image is a rendered PDF page
    page: int | None = None  # 0-based page index within source_pdf
    text_source: str = "ocr"  # ocr | pdf (embedded text layer)
    status: str = "queued"  # queued | ocr | extracting | done | error
    error: str | None = None


class ExtractedTxn(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    batch_id: int = Field(foreign_key="batch.id", index=True)
    image_id: int = Field(foreign_key="image.id")
    position: int = 0

    date_raw: str = ""
    amount_raw: str = ""
    date: dt.date | None = None
    amount: str | None = None  # signed decimal as string
    currency: str = "CHF"
    counterparty: str = ""
    purpose: str = ""
    line_ids: list = Field(default_factory=list, sa_column=Column(JSON))
    confidence: float = 1.0

    type: str = "withdrawal"  # withdrawal | deposit | transfer
    counterparty_account_id: str | None = None  # matched expense/revenue/asset account
    category: str | None = None
    budget_id: str | None = None
    flags: list = Field(default_factory=list, sa_column=Column(JSON))
    duplicate_of: str | None = None
    fingerprint: str = ""

    user_edited: list = Field(default_factory=list, sa_column=Column(JSON))
    reviewed: bool = False  # confirmed or skipped in the one-by-one review
    selected: bool = True
    status: str = "pending"  # pending | pushed | error | skipped
    firefly_id: str | None = None
    error: str | None = None


class Rule(SQLModel, table=True):
    """Learned from user corrections: counterparty pattern → account/category/budget."""

    id: int | None = Field(default=None, primary_key=True)
    pattern: str = Field(index=True)  # normalised counterparty substring
    counterparty_account_id: str | None = None
    counterparty_name: str | None = None
    category: str | None = None
    budget_id: str | None = None
    hits: int = 0
    created_at: datetime = Field(default_factory=now)


class Fingerprint(SQLModel, table=True):
    fingerprint: str = Field(primary_key=True)
    firefly_id: str
    created_at: datetime = Field(default_factory=now)
