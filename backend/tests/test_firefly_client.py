from datetime import date
from decimal import Decimal

import httpx
import pytest
import respx

from app.config import Settings
from app.firefly.client import FireflyClient, FireflyError, TxnPayload

BASE = "https://ff.test/api/v1"


@pytest.fixture
def settings(tmp_path):
    return Settings(firefly_url="https://ff.test", firefly_token="tok", data_dir=tmp_path, _env_file=None)


@respx.mock
async def test_accounts_paginates(settings):
    def page(n, total):
        return {
            "data": [{"id": str(n), "attributes": {"name": f"Acc {n}", "iban": None, "currency_code": "EUR"}}],
            "meta": {"pagination": {"total_pages": total}},
        }

    route = respx.get(f"{BASE}/accounts").mock(
        side_effect=[httpx.Response(200, json=page(1, 2)), httpx.Response(200, json=page(2, 2))]
    )
    async with FireflyClient(settings) as ff:
        accounts = await ff.accounts("asset")
    assert [a["name"] for a in accounts] == ["Acc 1", "Acc 2"]
    assert route.calls[0].request.headers["authorization"] == "Bearer tok"
    assert route.calls[1].request.url.params["page"] == "2"


@respx.mock
async def test_store_withdrawal_payload(settings):
    route = respx.post(f"{BASE}/transactions").mock(return_value=httpx.Response(200, json={"data": {"id": "42"}}))
    txn = TxnPayload(
        type="withdrawal", date=date(2026, 11, 12), amount=Decimal("-12.34"), description="EDEKA",
        asset_account_id="1", counterparty_name="Edeka", category_name="Groceries", tags=["screenshot-import"],
    )
    async with FireflyClient(settings) as ff:
        assert await ff.store_transaction(txn) == "42"
    body = route.calls[0].request.read()
    import json

    split = json.loads(body)["transactions"][0]
    assert split["amount"] == "12.34"
    assert split["source_id"] == "1"
    assert split["destination_name"] == "Edeka"
    assert split["category_name"] == "Groceries"
    assert json.loads(body)["error_if_duplicate_hash"] is True


def test_deposit_split_direction():
    split = TxnPayload(
        type="deposit", date=date(2026, 11, 1), amount=Decimal("2500"), description="Gehalt",
        asset_account_id="1", counterparty_name="ACME GmbH", budget_id="9",
    ).to_split()
    assert split["destination_id"] == "1"
    assert split["source_name"] == "ACME GmbH"
    assert "budget_id" not in split


@respx.mock
async def test_duplicate_error(settings):
    respx.post(f"{BASE}/transactions").mock(
        return_value=httpx.Response(422, json={"message": "Duplicate of transaction #7."})
    )
    txn = TxnPayload(type="withdrawal", date=date(2026, 11, 12), amount=Decimal("1"), description="x", asset_account_id="1")
    async with FireflyClient(settings) as ff:
        with pytest.raises(FireflyError) as err:
            await ff.store_transaction(txn)
    assert err.value.duplicate


async def test_dry_run_does_not_post(settings):
    settings.firefly_dry_run = True
    txn = TxnPayload(type="withdrawal", date=date(2026, 11, 12), amount=Decimal("1"), description="x", asset_account_id="1")
    async with FireflyClient(settings) as ff:
        assert await ff.store_transaction(txn) == "dry-run"
