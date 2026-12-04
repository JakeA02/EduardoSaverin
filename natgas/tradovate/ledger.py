"""Persist Tradovate demo snapshots and the order log for the dashboard module."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from natgas.config import TRADOVATE_ORDERS_PATH, TRADOVATE_STATUS_PATH, ensure_dirs

ORDER_COLUMNS = [
    "ts",
    "week_ending",
    "action",
    "side",
    "quantity",
    "symbol",
    "order_id",
    "status",
    "dry_run",
    "note",
]


def disconnected_snapshot(*, error: str | None = None) -> dict:
    return {
        "updated_at": datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC"),
        "broker": "tradovate",
        "is_demo": True,
        "connected": False,
        "account_id": None,
        "account_name": None,
        "symbol": None,
        "error": error
        or (
            "Tradovate demo not connected. Set TRADOVATE_USER and TRADOVATE_PASSWORD "
            "(demo login from NinjaTrader/Tradovate)."
        ),
        "cash": None,
        "intended": None,
        "position": None,
        "working_orders": [],
        "recent_orders": [],
    }


def load_snapshot() -> dict:
    ensure_dirs()
    if not TRADOVATE_STATUS_PATH.exists():
        return disconnected_snapshot()
    try:
        return json.loads(TRADOVATE_STATUS_PATH.read_text())
    except (OSError, json.JSONDecodeError):
        return disconnected_snapshot(error="Could not read data/paper/tradovate_status.json")


def save_snapshot(payload: dict) -> Path:
    ensure_dirs()
    TRADOVATE_STATUS_PATH.parent.mkdir(parents=True, exist_ok=True)
    TRADOVATE_STATUS_PATH.write_text(json.dumps(payload, indent=2, default=str) + "\n")
    return TRADOVATE_STATUS_PATH


def load_order_log(limit: int = 20) -> list[dict]:
    ensure_dirs()
    if not TRADOVATE_ORDERS_PATH.exists():
        return []
    df = pd.read_csv(TRADOVATE_ORDERS_PATH, dtype=str, keep_default_na=False)
    if df.empty:
        return []
    return df.tail(limit).iloc[::-1].to_dict(orient="records")


def append_order(row: dict) -> None:
    ensure_dirs()
    path = TRADOVATE_ORDERS_PATH
    frame = pd.DataFrame([{col: row.get(col, "") for col in ORDER_COLUMNS}])
    header = not path.exists()
    frame.to_csv(path, mode="a", header=header, index=False)


def dashboard_payload() -> dict:
    snap = load_snapshot()
    snap["recent_orders"] = load_order_log()
    return snap
