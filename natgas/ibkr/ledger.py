"""Persist IBKR paper snapshots and the order log for the dashboard module."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from natgas.config import IBKR_ACCOUNT_ID, IBKR_ORDERS_PATH, IBKR_STATUS_PATH, ensure_dirs

ORDER_COLUMNS = [
    "ts",
    "week_ending",
    "action",
    "side",
    "quantity",
    "conid",
    "local_id",
    "order_id",
    "status",
    "dry_run",
    "note",
]


def disconnected_snapshot(*, error: str | None = None) -> dict:
    return {
        "updated_at": datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC"),
        "account_id": IBKR_ACCOUNT_ID,
        "is_paper": True,
        "connected": False,
        "authenticated": False,
        "error": error
        or (
            "Client Portal Gateway not connected. Start it, log in at "
            "https://localhost:5000 with the paper username, then run "
            "`uv run natgas ibkr snapshot`."
        ),
        "net_liquidation": None,
        "excess_liquidity": None,
        "buying_power": None,
        "intended": None,
        "position": None,
        "working_orders": [],
        "recent_orders": [],
    }


def load_snapshot() -> dict:
    ensure_dirs()
    if not IBKR_STATUS_PATH.exists():
        return disconnected_snapshot()
    try:
        return json.loads(IBKR_STATUS_PATH.read_text())
    except (OSError, json.JSONDecodeError):
        return disconnected_snapshot(error="Could not read data/paper/ibkr_status.json")


def save_snapshot(payload: dict) -> Path:
    ensure_dirs()
    IBKR_STATUS_PATH.parent.mkdir(parents=True, exist_ok=True)
    IBKR_STATUS_PATH.write_text(json.dumps(payload, indent=2, default=str) + "\n")
    return IBKR_STATUS_PATH


def load_order_log(limit: int = 20) -> list[dict]:
    ensure_dirs()
    if not IBKR_ORDERS_PATH.exists():
        return []
    df = pd.read_csv(IBKR_ORDERS_PATH, dtype=str, keep_default_na=False)
    if df.empty:
        return []
    rows = df.tail(limit).iloc[::-1].to_dict(orient="records")
    return rows


def append_order(row: dict) -> None:
    ensure_dirs()
    path = IBKR_ORDERS_PATH
    frame = pd.DataFrame([{col: row.get(col, "") for col in ORDER_COLUMNS}])
    header = not path.exists()
    frame.to_csv(path, mode="a", header=header, index=False)


def dashboard_payload() -> dict:
    snap = load_snapshot()
    snap["recent_orders"] = load_order_log()
    return snap
