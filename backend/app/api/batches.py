import asyncio
import json
import shutil
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlmodel import Session, delete, func, select
from sse_starlette.sse import EventSourceResponse

from .. import events
from ..config import get_settings
from ..db.models import Batch, ExtractedTxn, Image
from ..db.session import get_session
from ..pipeline import pdf, runner

router = APIRouter(prefix="/api", tags=["batches"])
ALLOWED = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff", ".pdf"}


def _get_batch(session: Session, batch_id: int) -> Batch:
    batch = session.get(Batch, batch_id)
    if not batch:
        raise HTTPException(404, "Batch not found")
    return batch


@router.post("/batches")
async def create_batch(
    files: list[UploadFile] = File(...),
    profile_id: int | None = Form(None),
    asset_account_id: str | None = Form(None),
    session: Session = Depends(get_session),
):
    settings = get_settings()
    batch = Batch(profile_id=profile_id or None, asset_account_id=asset_account_id or None)
    session.add(batch)
    session.commit()
    images: list[Image] = []
    try:
        for upload in files:
            suffix = Path(upload.filename or "").suffix.lower() or ".png"
            if suffix not in ALLOWED:
                raise HTTPException(400, f"Unsupported file type: {upload.filename}")
            dest = settings.upload_dir / f"{batch.id}-{uuid.uuid4().hex[:8]}{suffix}"
            with dest.open("wb") as f:
                shutil.copyfileobj(upload.file, f)
            name = upload.filename or dest.name
            if suffix != ".pdf":
                images.append(Image(batch_id=batch.id, filename=name, path=settings.to_stored(dest)))
                continue
            # One reviewable image per PDF page; the text layer is read later in the pipeline.
            try:
                pages = pdf.render_pages(dest, settings.upload_dir, dest.stem, settings.pdf_dpi, settings.pdf_max_pages)
            except pdf.PdfError as exc:
                raise HTTPException(400, f"{name}: {exc}") from exc
            for i, page_png in enumerate(pages):
                label = f"{name} · p.{i + 1}" if len(pages) > 1 else name
                images.append(Image(batch_id=batch.id, filename=label, path=settings.to_stored(page_png),
                                    source_pdf=settings.to_stored(dest), page=i))
    except HTTPException:
        for f in settings.upload_dir.glob(f"{batch.id}-*"):
            f.unlink(missing_ok=True)
        session.delete(batch)
        session.commit()
        raise
    session.add_all(images)
    session.commit()
    runner.enqueue(batch.id)
    return {"id": batch.id}


@router.get("/batches")
def list_batches(session: Session = Depends(get_session)):
    batches = session.exec(select(Batch).order_by(Batch.created_at.desc()).limit(200)).all()
    counts = {
        (bid, status): n
        for bid, status, n in session.exec(
            select(ExtractedTxn.batch_id, ExtractedTxn.status, func.count()).group_by(
                ExtractedTxn.batch_id, ExtractedTxn.status
            )
        )
    }
    images = dict(session.exec(select(Image.batch_id, func.count()).group_by(Image.batch_id)).all())
    return [
        {
            **b.model_dump(),
            "images": images.get(b.id, 0),
            "pending": counts.get((b.id, "pending"), 0),
            "pushed": counts.get((b.id, "pushed"), 0),
            "errors": counts.get((b.id, "error"), 0),
        }
        for b in batches
    ]


@router.get("/batches/{batch_id}")
def get_batch(batch_id: int, session: Session = Depends(get_session)):
    batch = _get_batch(session, batch_id)
    images = session.exec(select(Image).where(Image.batch_id == batch_id).order_by(Image.id)).all()
    txns = session.exec(
        select(ExtractedTxn)
        .where(ExtractedTxn.batch_id == batch_id)
        .order_by(ExtractedTxn.image_id, ExtractedTxn.position)
    ).all()
    return {
        "batch": batch.model_dump(),
        "images": [i.model_dump(exclude={"path"}) for i in images],
        "transactions": [t.model_dump() for t in txns],
    }


@router.get("/batches/{batch_id}/events")
async def batch_events(batch_id: int):
    queue = events.subscribe(batch_id)

    async def stream():
        try:
            while True:
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=15)
                except asyncio.TimeoutError:
                    yield {"event": "ping", "data": "{}"}
                    continue
                yield {"event": event.pop("event"), "data": json.dumps(event)}
        finally:
            events.unsubscribe(batch_id, queue)

    return EventSourceResponse(stream())


class BatchPatch(BaseModel):
    asset_account_id: str | None = None
    profile_id: int | None = None


@router.patch("/batches/{batch_id}")
async def update_batch(batch_id: int, patch: BatchPatch, session: Session = Depends(get_session)):
    batch = _get_batch(session, batch_id)
    for key, value in patch.model_dump(exclude_unset=True).items():
        setattr(batch, key, value or None)
    session.add(batch)
    session.commit()
    # Account changed → recompute transfers, matches and duplicates. No LLM here so the dropdown
    # responds immediately; categories were already suggested while processing.
    await runner.enrich_batch(session, batch, await runner.firefly_meta(), categorise=False)
    return get_batch(batch_id, session)


@router.post("/batches/{batch_id}/reprocess")
def reprocess_batch(batch_id: int, session: Session = Depends(get_session)):
    batch = _get_batch(session, batch_id)
    if session.exec(select(ExtractedTxn).where(ExtractedTxn.batch_id == batch_id, ExtractedTxn.status == "pushed")).first():
        raise HTTPException(409, "Batch has pushed transactions; undo them first")
    session.exec(delete(ExtractedTxn).where(ExtractedTxn.batch_id == batch_id))
    for image in session.exec(select(Image).where(Image.batch_id == batch_id)):
        image.status, image.error = "queued", None
        session.add(image)
    batch.status, batch.error = "queued", None
    session.add(batch)
    session.commit()
    runner.enqueue(batch_id)
    return {"ok": True}


@router.delete("/batches/{batch_id}")
def delete_batch(batch_id: int, session: Session = Depends(get_session)):
    batch = _get_batch(session, batch_id)
    for f in get_settings().upload_dir.glob(f"{batch_id}-*"):
        f.unlink(missing_ok=True)
    for image in session.exec(select(Image).where(Image.batch_id == batch_id)):
        session.delete(image)
    session.exec(delete(ExtractedTxn).where(ExtractedTxn.batch_id == batch_id))
    session.delete(batch)
    session.commit()
    return {"ok": True}


@router.get("/images/{image_id}/file")
def image_file(image_id: int, session: Session = Depends(get_session)):
    image = session.get(Image, image_id)
    if not image:
        raise HTTPException(404)
    path = runner.processed_path(image)
    if not path.exists():
        path = get_settings().resolve(image.path)
    if not path.exists():
        raise HTTPException(404)
    return FileResponse(path)
