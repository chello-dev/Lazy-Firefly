"""Run OCR + LLM extraction on golden screenshots and report field-level accuracy.

Usage: uv run python backend/tests/eval_extraction.py [--model qwen3:14b] [--ocr paddle]

Each fixture is `<name>.png` (or `.jpg` / `.pdf`) plus `<name>.expected.json`:
  {"today": "YYYY-MM-DD", "transactions": [{"date": "...", "amount": "-1.23", "counterparty": "..."}]}
"""

import argparse
import asyncio
import json
import sys
import time
from datetime import date
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from rapidfuzz import fuzz  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.db.models import ExtractedTxn  # noqa: E402
from app.pipeline import pdf  # noqa: E402
from app.pipeline.extract import extract_transactions  # noqa: E402
from app.pipeline.layout import group_rows, render  # noqa: E402
from app.pipeline.ocr.base import get_engine  # noqa: E402
from app.pipeline.preprocess import preprocess  # noqa: E402
from app.pipeline.runner import normalise_txn  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures" / "screenshots"


def page_lines(source: Path, ocr, scratch: Path) -> list[list]:
    """OCR lines per page: one page for images; PDF pages use the text layer, else OCR."""
    if source.suffix.lower() != ".pdf":
        processed = scratch / source.name
        preprocess(source, processed)
        return [ocr.recognize(processed)]
    pages = []
    for i, png in enumerate(pdf.render_pages(source, scratch, source.stem)):
        lines = pdf.text_lines(source, i)
        if not pdf.has_text_layer(lines):
            processed = png.with_name(png.stem + ".processed.png")
            preprocess(png, processed)
            lines = ocr.recognize(processed)
        pages.append(lines)
    return pages


async def run_one(source: Path, expected: dict, ocr, scratch: Path) -> dict:
    today = date.fromisoformat(expected["today"])
    t0 = time.monotonic()
    pages = page_lines(source, ocr, scratch)
    t_ocr = time.monotonic() - t0
    transactions = []
    for lines in pages:
        transactions += (await extract_transactions(render(group_rows(lines)), today)).transactions
    t_llm = time.monotonic() - t0 - t_ocr

    got = []
    for t in transactions:
        txn = ExtractedTxn(batch_id=0, image_id=0, date_raw=t.date_raw, amount_raw=t.amount_raw, counterparty=t.counterparty)
        normalise_txn(txn, t.is_debit, today)
        got.append(txn)

    exp = expected["transactions"]
    stats = {"expected": len(exp), "extracted": len(got), "date": 0, "amount": 0, "counterparty": 0}
    for e, g in zip(exp, got):
        stats["date"] += str(g.date) == e["date"]
        stats["amount"] += g.amount is not None and Decimal(g.amount) == Decimal(e["amount"])
        stats["counterparty"] += fuzz.token_set_ratio(g.counterparty.lower(), e["counterparty"].lower()) >= 85
        if str(g.date) != e["date"] or g.amount is None or Decimal(g.amount) != Decimal(e["amount"]):
            print(f"  mismatch: expected {e} got date={g.date} amount={g.amount} ({g.date_raw!r}, {g.amount_raw!r})")
    stats["seconds"] = round(t_ocr + t_llm, 1)
    return stats


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model")
    parser.add_argument("--ocr")
    args = parser.parse_args()
    settings = get_settings()
    if args.model:
        settings.llm_model = args.model
    ocr = get_engine(args.ocr or settings.ocr_engine, settings.ocr_languages)
    scratch = settings.data_dir / "eval"
    scratch.mkdir(parents=True, exist_ok=True)

    totals = {"expected": 0, "extracted": 0, "date": 0, "amount": 0, "counterparty": 0}
    for expected_file in sorted(FIXTURES.glob("*.expected.json")):
        stem = expected_file.name.replace(".expected.json", "")
        source = next(p for p in sorted(FIXTURES.glob(f"{stem}.*")) if p.suffix.lower() in (".png", ".jpg", ".jpeg", ".pdf"))
        stats = await run_one(source, json.loads(expected_file.read_text()), ocr, scratch)
        print(f"{source.name}: {stats}")
        for k in totals:
            totals[k] += stats[k]

    n = totals["expected"] or 1
    print(f"\nmodel={settings.llm_model} ocr={ocr.name}")
    print(f"rows: {totals['extracted']}/{totals['expected']}")
    for field in ("date", "amount", "counterparty"):
        print(f"{field:>12}: {totals[field] / n:6.1%}")


if __name__ == "__main__":
    asyncio.run(main())
