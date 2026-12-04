"""Place and confirm Client Portal Gateway orders."""

from __future__ import annotations

from typing import Any

from natgas.ibkr.client import GatewayClient, IbkrError

MAX_REPLY_ROUNDS = 4


def _as_list(payload: Any) -> list:
    if payload is None:
        return []
    if isinstance(payload, list):
        return payload
    return [payload]


def reply_id(item: dict) -> str | None:
    for key in ("id", "replyid", "replyId"):
        value = item.get(key)
        if value:
            return str(value)
    return None


def needs_confirmation(payload: Any) -> list[str]:
    ids = []
    for item in _as_list(payload):
        if not isinstance(item, dict):
            continue
        if item.get("error"):
            continue
        rid = reply_id(item)
        if rid and (item.get("message") or item.get("messageIds")):
            ids.append(rid)
    return ids


def confirm_replies(client: GatewayClient, payload: Any) -> Any:
    """IBKR often returns a question instead of an order id; confirm up to a few rounds."""
    current = payload
    for _ in range(MAX_REPLY_ROUNDS):
        ids = needs_confirmation(current)
        if not ids:
            return current
        last = None
        for rid in ids:
            last = client.post(f"/iserver/reply/{rid}", {"confirmed": True})
        current = last
    return current


def place_market_order(
    client: GatewayClient,
    *,
    account_id: str,
    conid: int,
    side: str,
    quantity: int,
    local_id: str,
) -> Any:
    if quantity <= 0:
        raise IbkrError("quantity must be > 0")
    side_u = side.upper()
    if side_u not in {"BUY", "SELL"}:
        raise IbkrError(f"side must be BUY or SELL, got {side}")
    payload = {
        "orders": [
            {
                "acctId": account_id,
                "conid": int(conid),
                "orderType": "MKT",
                "quantity": int(quantity),
                "side": side_u,
                "tif": "DAY",
                "cOID": local_id,
            }
        ]
    }
    raw = client.post(f"/iserver/account/{account_id}/orders", payload)
    return confirm_replies(client, raw)


def extract_order_id(payload: Any) -> str | None:
    for item in _as_list(payload):
        if not isinstance(item, dict):
            continue
        for key in ("order_id", "orderId", "id"):
            value = item.get(key)
            if value is not None and not needs_confirmation([item]):
                return str(value)
        inner = item.get("order_id") or item.get("orderId")
        if inner:
            return str(inner)
    return None
