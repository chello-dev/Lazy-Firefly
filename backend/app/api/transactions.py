import datetime as dt
from decimal import Decimal, InvalidOperation

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlmodel import Session, select

from ..config import get_settings
from ..db.models import Batch, ExtractedTxn, Fingerprint, Image, Rule
from ..db.session import get_session
from ..firefly.client import FireflyClient, FireflyError, TxnPayload
from ..pipeline.enrich import rule_pattern

router = APIRouter(prefix="/api", tags=["transactions"])
LEARNABLE = {"counterparty_account_id", "category", "budget_id"}


class TxnPatch(BaseModel):
    date: dt.date | None = None
    amount: str | None = None
    counterparty: str | None = None
    purpose: str | None = None
    currency: str | None = None
    type: str | None = None
    counterparty_account_id: str | None = None
    category: str | None = None
    budget_id: str | None = None
    selected: bool | None = None
    reviewed: bool | None = None


@router.patch("/transactions/{txn_id}")
def update_transaction(txn_id: int, patch: TxnPatch, session: Session = Depends(get_session)):
    txn = session.get(ExtractedTxn, txn_id)
    if not txn:
        raise HTTPException(404)
    if txn.status == "pushed":
        raise HTTPException(409, "Already pushed; undo first")
    changes = patch.model_dump(exclude_unset=True)
    if "amount" in changes and changes["amount"] is not None:
        try:
            changes["amount"] = str(Decimal(changes["amount"].replace(",", ".")))
        except InvalidOperation as exc:
            raise HTTPException(422, "Invalid amount") from exc
        txn.flags = [f for f in txn.flags if f not in ("amount_error", "sign_inferred")]
    if "date" in changes and changes["date"] is not None:
        txn.flags = [f for f in txn.flags if f != "date_error"]
    if "type" in changes and changes["type"] not in ("withdrawal", "deposit", "transfer"):
        raise HTTPException(422, "Invalid type")
    for key, value in changes.items():
        setattr(txn, key, value)
    edited = set(txn.user_edited) | (set(changes) - {"selected", "reviewed"})
    txn.user_edited = sorted(edited)
    session.add(txn)
    session.commit()
    session.refresh(txn)
    return txn.model_dump()


def _payload(txn: ExtractedTxn, asset_id: str, raw_text: str) -> TxnPayload:
    amount = Decimal(txn.amount)
    asset, other = asset_id, txn.counterparty_account_id
    if txn.type == "transfer" and amount > 0:
        asset, other = other, asset_id  # incoming transfer: money flows from the other own account
    description = txn.purpose or txn.counterparty
    return TxnPayload(
        type=txn.type,
        date=txn.date,
        amount=amount,
        description=description[:255],
        asset_account_id=asset,
        counterparty_name=txn.counterparty or None,
        counterparty_account_id=other,
        currency_code=txn.currency or None,
        category_name=txn.category,
        budget_id=txn.budget_id,
        tags=[get_settings().import_tag, f"import-batch-{txn.batch_id}"],
        notes=f"Imported from screenshot.\nCounterparty: {txn.counterparty}\nPurpose: {txn.purpose}\n\nOCR: {raw_text}",
        external_id=txn.fingerprint or None,
    )


def _learn(session: Session, txn: ExtractedTxn, meta_names: dict[str, str]) -> None:
    """Persist the user's corrections as a rule for this counterparty."""
    if not LEARNABLE & set(txn.user_edited) or txn.type == "transfer":
        return
    pattern = rule_pattern(txn.counterparty)
    if not pattern:
        return
    rule = session.exec(select(Rule).where(Rule.pattern == pattern)).first() or Rule(pattern=pattern)
    rule.counterparty_account_id = txn.counterparty_account_id
    rule.counterparty_name = meta_names.get(txn.counterparty_account_id or "")
    rule.category = txn.category
    rule.budget_id = txn.budget_id
    rule.hits += 1
    session.add(rule)


class PushRequest(BaseModel):
    ids: list[int] | None = None  # default: all selected pending rows


@router.post("/batches/{batch_id}/push")
async def push_batch(batch_id: int, req: PushRequest, session: Session = Depends(get_session)):
    from ..pipeline.runner import firefly_meta

    batch = session.get(Batch, batch_id)
    if not batch:
        raise HTTPException(404)
    if not batch.asset_account_id:
        raise HTTPException(422, "Choose the Firefly asset account for this batch first")
    query = select(ExtractedTxn).where(ExtractedTxn.batch_id == batch_id, ExtractedTxn.status.in_(["pending", "error"]))
    txns = [t for t in session.exec(query) if (t.id in req.ids if req.ids is not None else t.selected)]

    meta = await firefly_meta()
    names = {a["id"]: a["name"] for k in ("expense", "revenue", "assets") for a in meta[k]}
    images = {i.id: i for i in session.exec(select(Image).where(Image.batch_id == batch_id))}
    results = []
    async with FireflyClient() as ff:
        for txn in txns:
            if txn.date is None or txn.amount is None:
                txn.status, txn.error = "error", "Missing date or amount"
            elif txn.type == "transfer" and not txn.counterparty_account_id:
                txn.status, txn.error = "error", "Transfer needs a target account"
            else:
                raw = " / ".join(
                    l["text"] for l in images[txn.image_id].ocr_lines if l["id"] in set(txn.line_ids)
                )
                try:
                    txn.firefly_id = await ff.store_transaction(_payload(txn, batch.asset_account_id, raw))
                    txn.status, txn.error = "pushed", None
                    if txn.firefly_id != "dry-run":
                        session.merge(Fingerprint(fingerprint=txn.fingerprint, firefly_id=txn.firefly_id))
                    _learn(session, txn, names)
                except FireflyError as exc:
                    txn.status = "error"
                    txn.error = "Firefly reports a duplicate" if exc.duplicate else str(exc)
            session.add(txn)
            session.commit()
            results.append({"id": txn.id, "status": txn.status, "error": txn.error, "firefly_id": txn.firefly_id})

    open_rows = session.exec(
        select(ExtractedTxn).where(
            ExtractedTxn.batch_id == batch_id,
            ExtractedTxn.status.in_(["pending", "error"]),
            ExtractedTxn.selected == True,  # noqa: E712
        )
    ).first()
    if results and not open_rows:
        batch.status = "done"
        session.add(batch)
        session.commit()
    return {"results": results}


@router.post("/transactions/{txn_id}/undo")
async def undo_transaction(txn_id: int, session: Session = Depends(get_session)):
    txn = session.get(ExtractedTxn, txn_id)
    if not txn or txn.status != "pushed":
        raise HTTPException(409, "Transaction is not pushed")
    try:
        async with FireflyClient() as ff:
            await ff.delete_transaction(txn.firefly_id)
    except FireflyError as exc:
        if exc.status != 404:
            raise HTTPException(502, str(exc)) from exc
    if fp := session.get(Fingerprint, txn.fingerprint):
        session.delete(fp)
    txn.status, txn.firefly_id, txn.selected = "pending", None, False
    batch = session.get(Batch, txn.batch_id)
    batch.status = "review"
    session.add_all([txn, batch])
    session.commit()
    session.refresh(txn)
    return txn.model_dump()


@router.post("/batches/{batch_id}/undo")
async def undo_batch(batch_id: int, session: Session = Depends(get_session)):
    pushed = session.exec(
        select(ExtractedTxn).where(ExtractedTxn.batch_id == batch_id, ExtractedTxn.status == "pushed")
    ).all()
    for txn in pushed:
        await undo_transaction(txn.id, session)
    return {"undone": len(pushed)}
