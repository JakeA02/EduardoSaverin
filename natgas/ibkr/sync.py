"""Sync the surprise-QG signal to IBKR paper. Dry-run unless `--submit`."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from natgas.config import IBKR_ACCOUNT_ID, IBKR_QG_CONID
from natgas.ibkr.client import GatewayClient, IbkrError
from natgas.ibkr.contracts import resolve_qg_front
from natgas.ibkr.intended import intended_position
from natgas.ibkr.ledger import append_order, save_snapshot
from natgas.ibkr.orders import extract_order_id, place_market_order
from natgas.ibkr.session import ensure_paper_session
from natgas.signal.translate import MAX_CONTRACTS

QG_SYMBOLS = {"QG", "QNG"}  # QNG sometimes appears as the IBKR description root


def _qg_symbol(symbol: str) -> bool:
    token = symbol.replace(" ", "/").split("/")[0]
    return token in QG_SYMBOLS or token.startswith("QG")


def _num(value) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _summary_amount(summary: Any, *keys: str) -> float | None:
    rows = summary if isinstance(summary, list) else (summary or {}).get("amount") if isinstance(summary, dict) else None
    if isinstance(summary, dict) and not rows:
        for key in keys:
            hit = summary.get(key)
            if isinstance(hit, dict) and "amount" in hit:
                return _num(hit["amount"])
            if hit is not None and not isinstance(hit, dict):
                return _num(hit)
        return None
    if not isinstance(rows, list):
        return None
    wanted = {k.lower() for k in keys}
    for row in rows:
        if not isinstance(row, dict):
            continue
        tag = str(row.get("tag") or row.get("key") or "").lower()
        if tag in wanted:
            return _num(row.get("amount") or row.get("value"))
    return None


def qg_signed_position(positions: Any, conid: int | None) -> dict | None:
    rows = positions if isinstance(positions, list) else []
    if isinstance(positions, dict):
        rows = positions.get("positions") or positions.get("data") or []
        if isinstance(rows, dict):
            rows = list(rows.values())
    best = None
    for row in rows:
        if not isinstance(row, dict):
            continue
        symbol = str(row.get("contractDesc") or row.get("ticker") or row.get("symbol") or "").upper()
        row_conid = row.get("conid") or row.get("conId")
        is_qg = _qg_symbol(symbol) or (
            conid is not None and row_conid is not None and int(row_conid) == int(conid)
        )
        if not is_qg:
            continue
        qty = _num(row.get("position") if row.get("position") is not None else row.get("qty"))
        if qty is None:
            continue
        best = {
            "conid": int(row_conid) if row_conid is not None else conid,
            "symbol": "QG",
            "description": row.get("contractDesc") or row.get("listingExchange"),
            "position": qty,
            "avg_cost": _num(row.get("avgCost") or row.get("avgPrice")),
            "mkt_price": _num(row.get("mktPrice") or row.get("markPrice")),
            "mkt_value": _num(row.get("mktValue")),
            "unrealized_pnl": _num(row.get("unrealizedPnl") or row.get("unrealizedPnL")),
        }
        if conid is not None and row_conid is not None and int(row_conid) == int(conid):
            return best
    return best


def working_orders(orders: Any, conid: int | None) -> list[dict]:
    payload = orders if isinstance(orders, dict) else {}
    rows = payload.get("orders") if isinstance(payload, dict) else orders
    if not isinstance(rows, list):
        rows = []
    out = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        row_conid = row.get("conid") or row.get("conidex")
        desc = str(row.get("description") or row.get("ticker") or "")
        if conid is not None and row_conid is not None:
            try:
                if int(str(row_conid).split("@")[0]) != int(conid) and "QG" not in desc.upper():
                    continue
            except ValueError:
                pass
        elif "QG" not in desc.upper() and not _qg_symbol(desc.upper()):
            continue
        out.append(
            {
                "order_id": row.get("orderId") or row.get("order_id"),
                "side": row.get("side"),
                "quantity": _num(row.get("remainingQuantity") or row.get("totalSize") or row.get("quantity")),
                "status": row.get("status"),
                "order_type": row.get("orderType"),
                "conid": row_conid,
            }
        )
    return out


def order_delta(desired: int, current: float | None) -> tuple[str | None, int]:
    """Return (BUY|SELL, qty) to move `current` to `desired`. Caps |desired| at MAX_CONTRACTS."""
    desired = max(-MAX_CONTRACTS, min(MAX_CONTRACTS, int(desired)))
    have = round(float(current or 0))
    delta = desired - have
    if delta == 0:
        return None, 0
    return ("BUY" if delta > 0 else "SELL"), abs(delta)


def _local_id(week: str, side: str, qty: int, now: datetime) -> str:
    stamp = now.strftime("%H%M%S")
    return f"ng-{week}-{side[0]}{qty}-{stamp}"[:40]


def take_snapshot(client: GatewayClient | None = None, *, now: datetime | None = None) -> dict:
    """Pull account/positions/orders. On gateway failure, persist a disconnected snapshot."""
    now = now or datetime.now(tz=UTC)
    intended = intended_position(now)
    client = client or GatewayClient()
    try:
        session = ensure_paper_session(client, account_id=IBKR_ACCOUNT_ID)
        contract = resolve_qg_front(client, conid_override=IBKR_QG_CONID or None)
        account = session["account_id"]
        summary = client.get(f"/portfolio/{account}/summary")
        positions = client.get(f"/portfolio/{account}/positions/0")
        orders = client.get("/iserver/account/orders")
        position = qg_signed_position(positions, contract["conid"])
        payload = {
            "updated_at": now.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC"),
            "account_id": account,
            "is_paper": True,
            "connected": True,
            "authenticated": True,
            "error": None,
            "net_liquidation": _summary_amount(summary, "netliquidation", "netliquidatingvalue"),
            "excess_liquidity": _summary_amount(summary, "excessliquidity"),
            "buying_power": _summary_amount(summary, "buyingpower"),
            "contract": contract,
            "intended": intended,
            "position": position,
            "working_orders": working_orders(orders, contract["conid"]),
            "recent_orders": [],
        }
    except IbkrError as exc:
        payload = {
            "updated_at": now.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC"),
            "account_id": IBKR_ACCOUNT_ID,
            "is_paper": True,
            "connected": False,
            "authenticated": False,
            "error": str(exc),
            "net_liquidation": None,
            "excess_liquidity": None,
            "buying_power": None,
            "contract": None,
            "intended": intended,
            "position": None,
            "working_orders": [],
            "recent_orders": [],
        }
    save_snapshot(payload)
    return payload


def sync_ibkr(
    *,
    submit: bool = False,
    client: GatewayClient | None = None,
    now: datetime | None = None,
) -> dict:
    """Bring the paper QG position in line with the intended signal.

    Default is dry-run. `--submit` places a DAY MKT order on the paper account.
    """
    now = now or datetime.now(tz=UTC)
    client = client or GatewayClient()
    session = ensure_paper_session(client, account_id=IBKR_ACCOUNT_ID)
    account = session["account_id"]
    intended = intended_position(now)
    contract = resolve_qg_front(client, conid_override=IBKR_QG_CONID or None)
    positions = client.get(f"/portfolio/{account}/positions/0")
    current = qg_signed_position(positions, contract["conid"])
    have = (current or {}).get("position") or 0
    side, qty = order_delta(int(intended["signed_qty"]), have)
    result: dict[str, Any] = {
        "account_id": account,
        "intended": intended,
        "current_qty": have,
        "desired_qty": intended["signed_qty"],
        "delta_side": side,
        "delta_qty": qty,
        "conid": contract["conid"],
        "submitted": False,
        "dry_run": not submit,
        "order": None,
        "note": "already in line" if side is None else (
            f"{'DRY-RUN ' if not submit else ''}{side} {qty} QG (conid {contract['conid']})"
        ),
    }
    if side is None:
        take_snapshot(client, now=now)
        return result

    local_id = _local_id(intended["week_ending"], side, qty, now)
    if not submit:
        append_order(
            {
                "ts": now.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "week_ending": intended["week_ending"],
                "action": "sync",
                "side": side,
                "quantity": qty,
                "conid": contract["conid"],
                "local_id": local_id,
                "order_id": "",
                "status": "dry-run",
                "dry_run": True,
                "note": result["note"],
            }
        )
        take_snapshot(client, now=now)
        return result

    placed = place_market_order(
        client,
        account_id=account,
        conid=int(contract["conid"]),
        side=side,
        quantity=qty,
        local_id=local_id,
    )
    order_id = extract_order_id(placed)
    result["submitted"] = True
    result["dry_run"] = False
    result["order"] = placed
    append_order(
        {
            "ts": now.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "week_ending": intended["week_ending"],
            "action": "sync",
            "side": side,
            "quantity": qty,
            "conid": contract["conid"],
            "local_id": local_id,
            "order_id": order_id or "",
            "status": "submitted",
            "dry_run": False,
            "note": result["note"],
        }
    )
    take_snapshot(client, now=now)
    return result
