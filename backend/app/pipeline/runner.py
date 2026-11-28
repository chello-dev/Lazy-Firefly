"""Orchestrates OCR → layout → LLM → normalise → enrich → dedupe for a batch."""

import asyncio
import logging
import time
from datetime import date
from decimal import Decimal
from pathlib import Path

from PIL import Image as PILImage
from sqlmodel import Session, select

from .. import events
from ..config import get_settings
from ..db.models import BankProfile, Batch, ExtractedTxn, Fingerprint, Image, Rule
from ..db.session import get_engine
from ..firefly.client import FireflyClient, FireflyError
from . import dedupe, enrich, pdf
from .extract import extract_transactions
from .layout import group_rows, line_ids_for_rows, render
from .llm import LlmError, chat_structured
from .normalize import ParseError, parse_amount, parse_date
from .ocr.base import OcrLine, get_engine as get_ocr_engine
from .preprocess import preprocess

log = logging.getLogger(__name__)
LOW_CONFIDENCE = 0.5

_queue: asyncio.Queue[int] = asyncio.Queue()
_meta_cache: tuple[float, dict] | None = None


# ---------------------------------------------------------------- Firefly metadata

async def firefly_meta(force: bool = False) -> dict:
    """Accounts, categories and budgets from Firefly, cached for 5 minutes. Empty on failure."""
    global _meta_cache
    if not force and _meta_cache and time.monotonic() - _meta_cache[0] < 300:
        return _meta_cache[1]
    try:
        async with FireflyClient() as ff:
            assets, expense, revenue, categories, budgets = await asyncio.gather(
                ff.accounts("asset"), ff.accounts("expense"), ff.accounts("revenue"),
                ff.categories(), ff.budgets(),
            )
    except FireflyError as exc:
        log.warning("Firefly metadata unavailable: %s", exc)
        return {"assets": [], "expense": [], "revenue": [], "categories": [], "budgets": [], "error": str(exc)}
    meta = {"assets": assets, "expense": expense, "revenue": revenue, "categories": categories, "budgets": budgets}
    _meta_cache = (time.monotonic(), meta)
    return meta


# ---------------------------------------------------------------- worker

def processed_path(image: Image) -> Path:
    src = get_settings().resolve(image.path)
    return src.with_name(src.stem + ".processed.png")


def enqueue(batch_id: int) -> None:
    _queue.put_nowait(batch_id)


async def worker() -> None:
    """Process batches one at a time so the local LLM is never asked to run two jobs in parallel."""
    while True:
        batch_id = await _queue.get()
        try:
            await process_batch(batch_id)
        except Exception as exc:  # noqa: BLE001 - surface any failure on the batch
            log.exception("Batch %s failed", batch_id)
            with Session(get_engine()) as session:
                batch = session.get(Batch, batch_id)
                batch.status, batch.error = "error", str(exc)
                session.add(batch)
                session.commit()
            events.publish(batch_id, "batch", status="error", error=str(exc))
        finally:
            _queue.task_done()


def _set_image_status(session: Session, image: Image, status: str, error: str | None = None) -> None:
    image.status, image.error = status, error
    session.add(image)
    session.commit()
    events.publish(image.batch_id, "image", image_id=image.id, status=status, error=error)


async def process_batch(batch_id: int) -> None:
    settings = get_settings()
    ocr = get_ocr_engine(settings.ocr_engine, settings.ocr_languages)
    with Session(get_engine()) as session:
        batch = session.get(Batch, batch_id)
        batch.status = "processing"
        session.add(batch)
        session.commit()
        events.publish(batch_id, "batch", status="processing")

        profiles = list(session.exec(select(BankProfile)))
        profile = session.get(BankProfile, batch.profile_id) if batch.profile_id else None
        images = list(session.exec(select(Image).where(Image.batch_id == batch_id).order_by(Image.id)))

        for image in images:
            try:
                await _process_image(session, image, ocr, profiles, profile, batch)
            except (LlmError, ParseError, OSError, pdf.PdfError) as exc:
                log.exception("Image %s failed", image.id)
                _set_image_status(session, image, "error", str(exc))

        meta = await firefly_meta()
        await enrich_batch(session, batch, meta)
        batch.status = "review"
        session.add(batch)
        session.commit()
        events.publish(batch_id, "batch", status="review")


async def _process_image(session, image: Image, ocr, profiles, profile, batch: Batch) -> None:
    settings = get_settings()
    src = settings.resolve(image.path)
    processed = processed_path(image)

    _set_image_status(session, image, "ocr")
    image.width, image.height = await asyncio.to_thread(preprocess, src, processed)
    lines: list[OcrLine] = []
    if image.source_pdf is not None and image.page is not None:
        lines = await asyncio.to_thread(pdf.text_lines, settings.resolve(image.source_pdf), image.page)
        if not pdf.has_text_layer(lines):
            lines = []  # scanned page → OCR the rendered image
    image.text_source = "pdf" if lines else "ocr"
    if not lines:
        lines = await asyncio.to_thread(ocr.recognize, processed)
    rows = group_rows(lines)
    image.ocr_lines = [l.to_dict() for l in lines]
    image.layout_text = render(rows)

    full_text = " ".join(l.text for l in lines)
    detected = profile or enrich.detect_profile(full_text, profiles)
    if detected and not batch.profile_id:
        batch.profile_id = detected.id
        session.add(batch)

    _set_image_status(session, image, "extracting")
    result = await extract_transactions(
        image.layout_text,
        date.today(),
        detected.hints if detected else None,
        detected.currency if detected else settings.default_currency,
    )
    image.detected_bank, image.detected_iban = result.bank_name, result.account_iban

    conf_by_line = {l.id: l.confidence for l in lines}
    for pos, t in enumerate(result.transactions):
        txn = ExtractedTxn(
            batch_id=image.batch_id, image_id=image.id, position=pos,
            date_raw=t.date_raw, amount_raw=t.amount_raw,
            counterparty=t.counterparty.strip(), purpose=t.purpose.strip(),
            currency=pick_currency(t.currency, t.amount_raw, detected.currency if detected else settings.default_currency),
            line_ids=line_ids_for_rows(rows, t.row_ids),
        )
        txn.confidence = min((conf_by_line.get(i, 1.0) for i in txn.line_ids), default=1.0)
        normalise_txn(txn, t.is_debit, date.today())
        session.add(txn)

    if settings.vlm_crosscheck:
        session.commit()  # don't hold the write lock during the VLM calls
        await vlm_crosscheck(session, image, lines)
    _set_image_status(session, image, "done")


def pick_currency(llm_currency: str | None, amount_raw: str, default: str) -> str:
    """Only trust a non-default currency if its ISO code is literally printed (OCR mangles symbols like €)."""
    code = (llm_currency or "").upper()[:3]
    if code and code != default and code in amount_raw.upper():
        return code
    return default


def normalise_txn(txn: ExtractedTxn, is_debit: bool | None, today: date) -> None:
    flags = [f for f in txn.flags if f not in ("date_error", "amount_error", "sign_inferred", "low_confidence")]
    try:
        txn.date = parse_date(txn.date_raw, today)
    except ParseError:
        txn.date = None
        flags.append("date_error")
    try:
        amount = parse_amount(txn.amount_raw)
        # Some apps show debits in red without a minus sign; trust the LLM's direction in that case.
        if is_debit and amount > 0 and not any(c in txn.amount_raw for c in "-−–+"):
            amount = -amount
            flags.append("sign_inferred")
        txn.amount = str(amount)
    except ParseError:
        txn.amount = None
        flags.append("amount_error")
    if txn.confidence < LOW_CONFIDENCE:
        flags.append("low_confidence")
    txn.flags = flags


async def vlm_crosscheck(session: Session, image: Image, lines: list[OcrLine]) -> None:
    """Ask a vision model to re-read date/amount for rows that failed validation or had low OCR confidence."""
    from pydantic import BaseModel

    class Reread(BaseModel):
        date_raw: str
        amount_raw: str

    settings = get_settings()
    by_id = {l.id: l for l in lines}
    txns = session.exec(select(ExtractedTxn).where(ExtractedTxn.image_id == image.id))
    for txn in txns:
        if not {"date_error", "amount_error", "low_confidence"} & set(txn.flags):
            continue
        boxes = [by_id[i] for i in txn.line_ids if i in by_id]
        if not boxes:
            continue
        crop_path = processed_path(image).with_name(f"{image.batch_id}-crop-{txn.id}.png")
        with PILImage.open(processed_path(image)) as img:
            x0 = 0
            y0 = max(min(b.y for b in boxes) - 0.03, 0) * img.height
            y1 = min(max(b.y + b.h for b in boxes) + 0.03, 1) * img.height
            img.crop((x0, y0, img.width, y1)).save(crop_path)
        try:
            out = await chat_structured(
                Reread,
                "Read the bank transaction in this image. Copy the booking date and amount exactly as printed.",
                f"Previous reading: date={txn.date_raw!r} amount={txn.amount_raw!r}. Correct it if wrong.",
                model=settings.vlm_model,
                images=[crop_path],
            )
        except LlmError as exc:
            log.warning("VLM cross-check failed for txn %s: %s", txn.id, exc)
            continue
        if (out.date_raw, out.amount_raw) != (txn.date_raw, txn.amount_raw):
            txn.date_raw, txn.amount_raw = out.date_raw, out.amount_raw
            normalise_txn(txn, None, date.today())
            txn.flags = [*txn.flags, "vlm_corrected"]
            session.add(txn)


# ---------------------------------------------------------------- enrichment & dedupe

def resolve_asset_account(session: Session, batch: Batch, meta: dict) -> str | None:
    if batch.asset_account_id:
        return batch.asset_account_id
    if batch.profile_id:
        profile = session.get(BankProfile, batch.profile_id)
        if profile:
            return profile.asset_account_id
    ibans = {
        (img.detected_iban or "").replace(" ", "").upper()
        for img in session.exec(select(Image).where(Image.batch_id == batch.id))
    } - {""}
    for acc in meta["assets"]:
        if (acc.get("iban") or "").replace(" ", "").upper() in ibans:
            return acc["id"]
    return None


async def enrich_batch(session: Session, batch: Batch, meta: dict, categorise: bool = True) -> None:
    """(Re)compute account, type, category, budget and duplicate status for all pending rows.

    Slow work (Firefly lookups, LLM categorisation) happens first without touching any row, so
    SQLite's write lock is only held for the short apply-and-commit at the end.
    """
    with session.no_autoflush:
        asset_id = resolve_asset_account(session, batch, meta)
        txns = list(
            session.exec(
                select(ExtractedTxn)
                .where(ExtractedTxn.batch_id == batch.id, ExtractedTxn.status == "pending")
                .order_by(ExtractedTxn.image_id, ExtractedTxn.position)
            )
        )
        rules = list(session.exec(select(Rule)))
        known_fingerprints = {fp.fingerprint: fp.firefly_id for fp in session.exec(select(Fingerprint))}
    session.commit()  # end the read transaction before the slow calls below

    existing: list[dict] = []
    days = [t.date for t in txns if t.date]
    if asset_id and (window := dedupe.date_range(days)):
        try:
            async with FireflyClient() as ff:
                existing = await ff.account_transactions(asset_id, *window)
        except FireflyError as exc:
            log.warning("Could not load existing transactions: %s", exc)

    asset = next((a for a in meta["assets"] if a["id"] == asset_id), None)
    budgets_by_name = {b["name"]: b["id"] for b in meta["budgets"]}
    plans: dict[int, dict] = {}
    to_categorise: list[enrich.CategoriseItem] = []
    seen: set[str] = set()
    for txn in txns:
        plan: dict = {}
        if asset and asset.get("currency_code"):
            plan["currency"] = asset["currency_code"]
        flags = [f for f in txn.flags if f not in ("duplicate", "duplicate_in_batch", "transfer", "rule", "no_account")]
        amount = Decimal(txn.amount) if txn.amount else None
        text = f"{txn.counterparty} {txn.purpose}"
        deselect = False

        if not asset_id:
            flags.append("no_account")

        # Counterparty / type
        transfer = enrich.detect_transfer(text, meta["assets"], asset_id) if asset_id else None
        rule = enrich.match_rule(txn.counterparty, rules)
        if transfer:
            plan["type"], plan["counterparty_account_id"] = "transfer", transfer["id"]
            flags.append("transfer")
        else:
            plan["type"] = "deposit" if amount is not None and amount > 0 else "withdrawal"
            if rule and rule.counterparty_account_id:
                plan["counterparty_account_id"] = rule.counterparty_account_id
            else:
                pool = meta["revenue"] if plan["type"] == "deposit" else meta["expense"]
                match = enrich.match_account(txn.counterparty, pool)
                plan["counterparty_account_id"] = match["id"] if match else None

        # Category / budget: rules first, then the LLM picks from the user's lists (batched below)
        if rule:
            flags.append("rule")
            plan["category"] = rule.category or txn.category
            plan["budget_id"] = rule.budget_id or txn.budget_id
        elif categorise and not txn.category and plan["type"] != "transfer":
            to_categorise.append(
                enrich.CategoriseItem(
                    txn.id, txn.counterparty, txn.purpose, txn.amount or txn.amount_raw,
                    allow_budget=plan["type"] == "withdrawal",
                )
            )

        # Duplicates
        fingerprint = dedupe.fingerprint(asset_id or "", txn.date, amount, txn.counterparty)
        duplicate_of = None
        if fingerprint in seen:
            flags.append("duplicate_in_batch")
            deselect = True
        elif fingerprint in known_fingerprints:
            duplicate_of = known_fingerprints[fingerprint]
        else:
            duplicate_of = dedupe.find_firefly_duplicate(txn.date, amount, text, existing)
        if duplicate_of:
            flags.append("duplicate")
            deselect = True
        seen.add(fingerprint)

        if {"date_error", "amount_error"} & set(flags):
            deselect = True
        plan.update(fingerprint=fingerprint, duplicate_of=duplicate_of, flags=flags, deselect=deselect)
        plans[txn.id] = plan

    if to_categorise:
        events.publish(batch.id, "batch", status=batch.status, step=f"categorising {len(to_categorise)} rows")
        results = await enrich.categorise_many(
            to_categorise, [c["name"] for c in meta["categories"]], list(budgets_by_name)
        )
        for txn_id, (category, budget) in results.items():
            plans[txn_id]["category"] = category
            plans[txn_id]["budget_id"] = budgets_by_name.get(budget) if budget else None

    # Apply everything in one short write transaction. Rows were reloaded after the commit above, so
    # edits made in the UI meanwhile are visible here and are not overwritten.
    if asset_id and batch.asset_account_id != asset_id:
        batch.asset_account_id = asset_id
        session.add(batch)
    for txn in txns:
        if txn.status != "pending":
            continue
        plan = plans[txn.id]
        if plan.pop("deselect"):
            txn.selected = False
        for key, value in plan.items():
            if key not in txn.user_edited:
                setattr(txn, key, value)
        session.add(txn)
    session.commit()


def recover_interrupted() -> None:
    """Restart batches that were queued or mid-processing when the server stopped (the queue is in memory)."""
    with Session(get_engine()) as session:
        stuck = session.exec(select(Batch).where(Batch.status.in_(["queued", "processing"]))).all()
        for batch in stuck:
            pending = session.exec(
                select(ExtractedTxn).where(ExtractedTxn.batch_id == batch.id, ExtractedTxn.status == "pending")
            ).all()
            for txn in pending:
                session.delete(txn)
            for image in session.exec(select(Image).where(Image.batch_id == batch.id)):
                image.status, image.error = "queued", None
                session.add(image)
            batch.status, batch.error = "queued", None
            session.add(batch)
            log.info("Re-queueing interrupted batch %s", batch.id)
        session.commit()
        for batch in stuck:
            enqueue(batch.id)
