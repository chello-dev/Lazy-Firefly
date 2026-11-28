import json
from datetime import date

import httpx
import pytest
import respx
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.config import get_settings
from app.db import session as db_session
from app.db.models import Batch, ExtractedTxn, Fingerprint, Image, Rule
from app.pipeline import runner

FF = "https://ff.test/api/v1"
EMPTY = {"data": [], "meta": {"pagination": {"total_pages": 1}}}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("FIREFLY_URL", "https://ff.test")
    monkeypatch.setenv("FIREFLY_TOKEN", "tok")
    monkeypatch.setenv("FIREFLY_DRY_RUN", "false")
    get_settings.cache_clear()
    db_session._engine = None
    runner._meta_cache = None
    from app.main import app

    with TestClient(app) as c:
        yield c
    get_settings.cache_clear()
    db_session._engine = None


def seed() -> tuple[int, int]:
    with Session(db_session.get_engine()) as s:
        batch = Batch(status="review", asset_account_id="1")
        s.add(batch)
        s.commit()
        image = Image(batch_id=batch.id, filename="x.png", path="/nonexistent.png",
                      ocr_lines=[{"id": 0, "text": "REWE Markt 4711", "x": 0, "y": 0, "w": 1, "h": 0.1, "confidence": 1}])
        s.add(image)
        s.commit()
        txn = ExtractedTxn(batch_id=batch.id, image_id=image.id, date=date(2026, 11, 26), amount="-23.47",
                           counterparty="REWE Markt 4711", purpose="Kartenzahlung", line_ids=[0], fingerprint="fp1")
        s.add(txn)
        s.commit()
        return batch.id, txn.id


def mock_meta():
    respx.get(f"{FF}/accounts").mock(return_value=httpx.Response(200, json=EMPTY))
    respx.get(f"{FF}/categories").mock(return_value=httpx.Response(200, json=EMPTY))
    respx.get(f"{FF}/budgets").mock(return_value=httpx.Response(200, json=EMPTY))


@respx.mock
def test_edit_push_learn_undo(client):
    batch_id, txn_id = seed()
    mock_meta()
    store = respx.post(f"{FF}/transactions").mock(return_value=httpx.Response(200, json={"data": {"id": "77"}}))
    delete = respx.delete(f"{FF}/transactions/77").mock(return_value=httpx.Response(204))

    r = client.patch(f"/api/transactions/{txn_id}", json={"category": "Groceries"})
    assert r.status_code == 200 and r.json()["user_edited"] == ["category"]

    r = client.post(f"/api/batches/{batch_id}/push", json={})
    assert r.json()["results"] == [{"id": txn_id, "status": "pushed", "error": None, "firefly_id": "77"}]
    split = json.loads(store.calls[0].request.read())["transactions"][0]
    assert split["type"] == "withdrawal" and split["amount"] == "23.47" and split["source_id"] == "1"
    assert split["destination_name"] == "REWE Markt 4711" and split["category_name"] == "Groceries"
    assert "screenshot-import" in split["tags"] and split["external_id"] == "fp1"

    with Session(db_session.get_engine()) as s:
        rule = s.exec(select(Rule)).one()
        assert (rule.pattern, rule.category) == ("rewe markt", "Groceries")
        assert s.get(Fingerprint, "fp1").firefly_id == "77"

    r = client.post(f"/api/transactions/{txn_id}/undo")
    assert r.status_code == 200 and r.json()["status"] == "pending"
    assert delete.called
    with Session(db_session.get_engine()) as s:
        assert s.get(Fingerprint, "fp1") is None


@respx.mock
def test_push_reports_firefly_duplicate(client):
    batch_id, txn_id = seed()
    mock_meta()
    respx.post(f"{FF}/transactions").mock(
        return_value=httpx.Response(422, json={"message": "Duplicate of transaction #5."})
    )
    r = client.post(f"/api/batches/{batch_id}/push", json={})
    assert r.json()["results"][0]["error"] == "Firefly reports a duplicate"


def test_push_requires_account(client):
    batch_id, _ = seed()
    client.patch(f"/api/batches/{batch_id}", json={"asset_account_id": None})
    assert client.post(f"/api/batches/{batch_id}/push", json={}).status_code == 422


STATEMENT = __import__("pathlib").Path(__file__).parent / "fixtures" / "screenshots" / "synthetic_statement.pdf"


def test_pdf_upload_creates_one_image_per_page(client, monkeypatch):
    queued = []
    monkeypatch.setattr(runner, "enqueue", queued.append)
    with STATEMENT.open("rb") as f:
        r = client.post("/api/batches", files={"files": ("auszug.pdf", f, "application/pdf")})
    assert r.status_code == 200
    batch_id = r.json()["id"]
    assert queued == [batch_id]
    images = client.get(f"/api/batches/{batch_id}").json()["images"]
    assert [(i["filename"], i["page"]) for i in images] == [("auszug.pdf · p.1", 0), ("auszug.pdf · p.2", 1)]
    assert all(i["source_pdf"].endswith(".pdf") for i in images)
    assert client.get(f"/api/images/{images[1]['id']}/file").headers["content-type"] == "image/png"
    with Session(db_session.get_engine()) as session:
        rows = session.exec(select(Image).where(Image.batch_id == batch_id)).all()
    assert all(r.path.startswith("uploads/") and r.source_pdf.startswith("uploads/") for r in rows)


def test_bad_pdf_upload_is_rejected_and_cleaned_up(client, monkeypatch, tmp_path):
    monkeypatch.setattr(runner, "enqueue", lambda _: None)
    r = client.post("/api/batches", files={"files": ("broken.pdf", b"not a pdf", "application/pdf")})
    assert r.status_code == 400 and "broken.pdf" in r.json()["detail"]
    assert client.get("/api/batches").json() == []
    assert not list((tmp_path / "uploads").glob("*"))


def test_migration_adds_new_columns_and_keeps_rows(tmp_path, monkeypatch):
    import sqlite3

    db = tmp_path / "lazy-firefly.db"
    con = sqlite3.connect(db)
    con.execute(
        "CREATE TABLE image (id INTEGER PRIMARY KEY, batch_id INTEGER NOT NULL, filename VARCHAR NOT NULL, "
        "path VARCHAR NOT NULL, width INTEGER, height INTEGER, ocr_lines JSON, layout_text VARCHAR, "
        "detected_bank VARCHAR, detected_iban VARCHAR, status VARCHAR, error VARCHAR)"
    )
    con.execute("INSERT INTO image (id, batch_id, filename, path, status) VALUES (1, 1, 'old.png', '/x.png', 'done')")
    con.commit()
    con.close()

    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    get_settings.cache_clear()
    db_session._engine = None
    try:
        with Session(db_session.get_engine()) as s:
            image = s.get(Image, 1)
            assert image.filename == "old.png"
            assert image.source_pdf is None and image.page is None and image.text_source == "ocr"
    finally:
        get_settings.cache_clear()
        db_session._engine = None


def test_enrich_does_not_hold_write_lock_during_llm(client, monkeypatch):
    """While categorisation waits on the LLM, other requests must be able to write."""
    import asyncio

    from app.pipeline import enrich

    batch_id, txn_id = seed()
    with Session(db_session.get_engine()) as s:
        txn = s.get(ExtractedTxn, txn_id)
        txn.category = None
        s.add(txn)
        s.commit()
    meta = {"assets": [{"id": "1", "name": "Giro", "iban": None, "currency_code": "CHF"}], "expense": [],
            "revenue": [], "categories": [{"id": "1", "name": "Lebensmittel"}], "budgets": []}
    wrote_during_llm = []

    async def slow_llm(items, categories, budgets):
        # Simulate another request writing while the LLM call is in flight.
        with Session(db_session.get_engine()) as other:
            row = other.get(ExtractedTxn, txn_id)
            row.purpose = "edited by user"
            row.user_edited = ["purpose"]
            other.add(row)
            other.commit()
            wrote_during_llm.append(True)
        await asyncio.sleep(0)
        return {txn_id: ("Lebensmittel", None)}

    monkeypatch.setattr(enrich, "categorise_many", slow_llm)
    monkeypatch.setattr(runner.FireflyClient, "account_transactions", lambda *a, **k: asyncio.sleep(0, []))

    async def run():
        with Session(db_session.get_engine()) as s:
            await runner.enrich_batch(s, s.get(Batch, batch_id), meta)

    asyncio.run(run())
    assert wrote_during_llm == [True]
    with Session(db_session.get_engine()) as s:
        txn = s.get(ExtractedTxn, txn_id)
        assert txn.category == "Lebensmittel"
        assert txn.purpose == "edited by user"  # concurrent edit kept
        assert txn.currency == "CHF"


def test_recover_interrupted_requeues_and_clears_rows(client, monkeypatch):
    batch_id, _ = seed()
    with Session(db_session.get_engine()) as s:
        batch = s.get(Batch, batch_id)
        batch.status = "processing"
        s.add(batch)
        s.commit()
    queued = []
    monkeypatch.setattr(runner, "enqueue", queued.append)
    runner.recover_interrupted()
    assert queued == [batch_id]
    with Session(db_session.get_engine()) as s:
        assert s.get(Batch, batch_id).status == "queued"
        assert s.exec(select(ExtractedTxn).where(ExtractedTxn.batch_id == batch_id)).all() == []


def test_reviewed_flag_is_not_a_user_edit(client):
    _, txn_id = seed()
    r = client.patch(f"/api/transactions/{txn_id}", json={"reviewed": True, "selected": False})
    assert r.status_code == 200
    body = r.json()
    assert body["reviewed"] is True and body["selected"] is False
    assert body["user_edited"] == []
