"""Sync the surprise-QG signal to Tradovate demo. Dry-run unless `--submit`."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from natgas.config import TRADOVATE_ACCOUNT
from natgas.ibkr.intended import intended_position
from natgas.ibkr.sync import order_delta
from natgas.tradovate.client import TradovateClient, TradovateError, is_demo_host
from natgas.tradovate.contracts import contract_name, resolve_qg_front
from natgas.tradovate.ledger import append_order, save_snapshot


def _num(value) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def pick_account(accounts: Any, *, name: str | None = None) -> dict:
    rows = accounts if isinstance(accounts, list) else []
    active = [r for r in rows if isinstance(r, dict) and r.get("active", True)]
    pool = active or [r for r in rows if isinstance(r, dict)]
    if not pool:
        raise TradovateError("Tradovate returned no accounts")
    wanted = (name or TRADOVATE_ACCOUNT or "").strip()
    if wanted:
        for row in pool:
            if str(row.get("name") or "") == wanted or str(row.get("id")) == wanted:
                return row
        raise TradovateError(f"Tradovate account {wanted!r} not in account/list")
    demo = [r for r in pool if str(r.get("name") or "").upper().startswith("DEMO")]
    return (demo or pool)[0]


def qg_net_pos(positions: Any, contract_id: int | None, symbol: str, names: dict[int, str]) -> dict | None:
    rows = positions if isinstance(positions, list) else []
    best = None
    for row in rows:
        if not isinstance(row, dict):
            continue
        cid = row.get("contractId")
        label = names.get(int(cid), "") if cid is not None else ""
        is_qg = (contract_id is not None and cid == contract_id) or (
            label.upper().replace(".", "").startswith("QG")
        )
        if not is_qg:
            continue
        qty = int(row.get("netPos") or 0)
        best = {
            "contract_id": cid,
            "symbol": label or symbol,
            "position": qty,
            "net_price": _num(row.get("netPrice")),
        }
        if contract_id is not None and cid == contract_id:
            return best
    return best


def take_snapshot(client: TradovateClient | None = None, *, now: datetime | None = None) -> dict:
    now = now or datetime.now(tz=UTC)
    intended = intended_position(now)
    try:
        client = client or TradovateClient()
        auth = client.login() or {}
        accounts = client.get("/account/list") or []
        account = pick_account(accounts)
        contract = resolve_qg_front(client)
        names: dict[int, str] = {}
        if contract.get("id") is not None:
            names[int(contract["id"])] = contract["name"]
        positions = client.get("/position/list") or []
        for row in positions if isinstance(positions, list) else []:
            cid = row.get("contractId") if isinstance(row, dict) else None
            if cid is not None:
                contract_name(client, int(cid), names)
        cash_rows = client.get("/cashBalance/list") or []
        cash = None
        for row in cash_rows if isinstance(cash_rows, list) else []:
            if not isinstance(row, dict):
                continue
            if row.get("accountId") == account.get("id"):
                cash = _num(row.get("amount") or row.get("realizedPnL") or row.get("cashBalance"))
                break
        orders = client.get("/order/list") or []
        working = []
        for row in orders if isinstance(orders, list) else []:
            if not isinstance(row, dict):
                continue
            status = str(row.get("ordStatus") or row.get("status") or "")
            if status.lower() in {"filled", "cancelled", "canceled", "rejected", "expired"}:
                continue
            cid = row.get("contractId")
            working.append(
                {
                    "order_id": row.get("id"),
                    "side": row.get("action"),
                    "quantity": row.get("orderQty"),
                    "status": status,
                    "symbol": names.get(int(cid), "") if cid is not None else "",
                }
            )
        payload = {
            "updated_at": now.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC"),
            "broker": "tradovate",
            "is_demo": is_demo_host(client.base_url),
            "connected": True,
            "account_id": account.get("id"),
            "account_name": account.get("name"),
            "user": auth.get("name"),
            "symbol": contract["name"],
            "contract_id": contract.get("id"),
            "error": None,
            "cash": cash,
            "intended": intended,
            "position": qg_net_pos(positions, contract.get("id"), contract["name"], names),
            "working_orders": working,
            "recent_orders": [],
        }
    except TradovateError as exc:
        payload = {
            "updated_at": now.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC"),
            "broker": "tradovate",
            "is_demo": True,
            "connected": False,
            "account_id": None,
            "account_name": None,
            "symbol": None,
            "error": str(exc),
            "cash": None,
            "intended": intended,
            "position": None,
            "working_orders": [],
            "recent_orders": [],
        }
    save_snapshot(payload)
    return payload


def sync_tradovate(
    *,
    submit: bool = False,
    client: TradovateClient | None = None,
    now: datetime | None = None,
) -> dict:
    now = now or datetime.now(tz=UTC)
    client = client or TradovateClient()
    client.login()
    accounts = client.get("/account/list") or []
    account = pick_account(accounts)
    intended = intended_position(now)
    contract = resolve_qg_front(client)
    names: dict[int, str] = {}
    if contract.get("id") is not None:
        names[int(contract["id"])] = contract["name"]
    positions = client.get("/position/list") or []
    current = qg_net_pos(positions, contract.get("id"), contract["name"], names)
    have = (current or {}).get("position") or 0
    side, qty = order_delta(int(intended["signed_qty"]), have)
    action = None if side is None else ("Buy" if side == "BUY" else "Sell")
    result: dict[str, Any] = {
        "account_id": account.get("id"),
        "account_name": account.get("name"),
        "intended": intended,
        "current_qty": have,
        "desired_qty": intended["signed_qty"],
        "delta_side": side,
        "delta_qty": qty,
        "symbol": contract["name"],
        "submitted": False,
        "dry_run": not submit,
        "order": None,
        "note": "already in line" if side is None else (
            f"{'DRY-RUN ' if not submit else ''}{action} {qty} {contract['name']}"
        ),
    }
    if side is None:
        take_snapshot(client, now=now)
        return result

    if not submit:
        append_order(
            {
                "ts": now.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "week_ending": intended["week_ending"],
                "action": "sync",
                "side": action,
                "quantity": qty,
                "symbol": contract["name"],
                "order_id": "",
                "status": "dry-run",
                "dry_run": True,
                "note": result["note"],
            }
        )
        take_snapshot(client, now=now)
        return result

    placed = client.post(
        "/order/placeorder",
        {
            "accountId": account.get("id"),
            "accountSpec": account.get("name"),
            "action": action,
            "symbol": contract["name"],
            "orderQty": int(qty),
            "orderType": "Market",
            "timeInForce": "Day",
            "isAutomated": True,
            "text": f"eduardo {intended['week_ending']} {intended['reason']}"[:60],
        },
    )
    if isinstance(placed, dict) and placed.get("failureReason") not in {None, "Success"}:
        raise TradovateError(
            f"Tradovate order rejected: {placed.get('failureReason')} {placed.get('failureText')}"
        )
    order_id = (placed or {}).get("orderId") if isinstance(placed, dict) else None
    result["submitted"] = True
    result["dry_run"] = False
    result["order"] = placed
    result["note"] = f"{action} {qty} {contract['name']}"
    append_order(
        {
            "ts": now.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "week_ending": intended["week_ending"],
            "action": "sync",
            "side": action,
            "quantity": qty,
            "symbol": contract["name"],
            "order_id": order_id or "",
            "status": "submitted",
            "dry_run": False,
            "note": result["note"],
        }
    )
    take_snapshot(client, now=now)
    return result
