"""Minimal async client for the Firefly III REST API (v1)."""

import logging
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

import httpx

from ..config import Settings, get_settings

log = logging.getLogger(__name__)


class FireflyError(RuntimeError):
    def __init__(self, message: str, status: int | None = None, duplicate: bool = False):
        super().__init__(message)
        self.status = status
        self.duplicate = duplicate


@dataclass
class TxnPayload:
    type: str  # withdrawal | deposit | transfer
    date: date
    amount: Decimal  # always positive
    description: str
    asset_account_id: str
    counterparty_name: str | None = None
    counterparty_account_id: str | None = None  # expense/revenue or (for transfers) asset account
    currency_code: str | None = None
    category_name: str | None = None
    budget_id: str | None = None
    tags: list[str] | None = None
    notes: str | None = None
    external_id: str | None = None

    def to_split(self) -> dict:
        split: dict = {
            "type": self.type,
            "date": self.date.isoformat(),
            "amount": str(abs(self.amount)),
            "description": self.description or self.counterparty_name or "(no description)",
        }
        other_id, other_name = self.counterparty_account_id, self.counterparty_name
        if self.type == "deposit":
            split["destination_id"] = self.asset_account_id
            split["source_id" if other_id else "source_name"] = other_id or other_name
        else:
            split["source_id"] = self.asset_account_id
            split["destination_id" if other_id else "destination_name"] = other_id or other_name
        optional = {
            "currency_code": self.currency_code,
            "category_name": self.category_name,
            "budget_id": self.budget_id if self.type == "withdrawal" else None,
            "tags": self.tags,
            "notes": self.notes,
            "external_id": self.external_id,
        }
        split.update({k: v for k, v in optional.items() if v})
        return split


class FireflyClient:
    def __init__(self, settings: Settings | None = None, transport: httpx.AsyncBaseTransport | None = None):
        self.settings = settings or get_settings()
        self._client = httpx.AsyncClient(
            base_url=self.settings.firefly_url.rstrip("/") + "/api/v1",
            headers={
                "Authorization": f"Bearer {self.settings.firefly_token}",
                "Accept": "application/vnd.api+json",
                "Content-Type": "application/json",
            },
            timeout=30,
            transport=transport,
        )

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        await self._client.aclose()

    async def _request(self, method: str, path: str, **kwargs) -> dict:
        if not self.settings.firefly_url or not self.settings.firefly_token:
            raise FireflyError("Firefly URL/token not configured")
        try:
            resp = await self._client.request(method, path, **kwargs)
        except httpx.HTTPError as exc:
            raise FireflyError(f"Firefly request failed: {exc}") from exc
        if resp.status_code >= 400:
            body = resp.text
            raise FireflyError(
                f"Firefly {method} {path} → {resp.status_code}: {body[:500]}",
                status=resp.status_code,
                duplicate="Duplicate of transaction" in body,
            )
        return resp.json() if resp.content else {}

    async def _paginate(self, path: str, params: dict | None = None) -> list[dict]:
        items, page = [], 1
        while True:
            data = await self._request("GET", path, params={**(params or {}), "page": page, "limit": 500})
            items.extend(data.get("data", []))
            pagination = data.get("meta", {}).get("pagination", {})
            if page >= pagination.get("total_pages", 1):
                return items
            page += 1

    async def about(self) -> dict:
        return (await self._request("GET", "/about"))["data"]

    async def accounts(self, type_: str) -> list[dict]:
        """type_: asset | expense | revenue | liabilities"""
        return [
            {
                "id": a["id"],
                "name": a["attributes"]["name"],
                "iban": a["attributes"].get("iban"),
                "currency_code": a["attributes"].get("currency_code"),
                "active": a["attributes"].get("active", True),
            }
            for a in await self._paginate("/accounts", {"type": type_})
        ]

    async def categories(self) -> list[dict]:
        return [{"id": c["id"], "name": c["attributes"]["name"]} for c in await self._paginate("/categories")]

    async def budgets(self) -> list[dict]:
        return [
            {"id": b["id"], "name": b["attributes"]["name"]}
            for b in await self._paginate("/budgets")
            if b["attributes"].get("active", True)
        ]

    async def account_transactions(self, account_id: str, start: date, end: date) -> list[dict]:
        """Flattened splits of an account in a date range."""
        groups = await self._paginate(
            f"/accounts/{account_id}/transactions", {"start": start.isoformat(), "end": end.isoformat()}
        )
        splits = []
        for group in groups:
            for split in group["attributes"]["transactions"]:
                splits.append(
                    {
                        "group_id": group["id"],
                        "type": split["type"],
                        "date": split["date"][:10],
                        "amount": split["amount"],
                        "description": split.get("description") or "",
                        "source_name": split.get("source_name") or "",
                        "destination_name": split.get("destination_name") or "",
                        "external_id": split.get("external_id"),
                    }
                )
        return splits

    async def store_transaction(self, txn: TxnPayload) -> str:
        """Create a transaction group; returns its id (or a fake id in dry-run mode)."""
        body = {"error_if_duplicate_hash": True, "apply_rules": True, "transactions": [txn.to_split()]}
        if self.settings.firefly_dry_run:
            log.info("DRY RUN POST /transactions %s", body)
            return "dry-run"
        data = await self._request("POST", "/transactions", json=body)
        return data["data"]["id"]

    async def delete_transaction(self, group_id: str) -> None:
        if self.settings.firefly_dry_run or group_id == "dry-run":
            log.info("DRY RUN DELETE /transactions/%s", group_id)
            return
        await self._request("DELETE", f"/transactions/{group_id}")

    def transaction_url(self, group_id: str) -> str:
        return f"{self.settings.firefly_url.rstrip('/')}/transactions/show/{group_id}"
