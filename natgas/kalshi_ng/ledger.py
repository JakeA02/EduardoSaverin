"""Persist Kalshi NG demo snapshots and the order log for the dashboard module."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from natgas.config import KALSHI_NG_ORDERS_PATH, KALSHI_NG_STATUS_PATH, ensure_dirs

ORDER_COLUMNS = [
    "ts",
    "week_ending",
    "action",
    "side",
    "quantity",
    "ticker",
    "event_ticker",
    "order_id",
    "status",
    "dry_run",
    "note",
]


def disconnected_snapshot(*, error: str | None = None) -> dict:
    return {
        "updated_at": datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC"),
        "broker": "kalshi",
        "venue": "kalshi-demo",
        "is_demo": True,
        "connected": False,
        "series": "KXNATGASW",
        "ws_url": None,
        "error": error
        or (
            "Kalshi demo not connected. Set KALSHI_API_KEY_ID and rsa.txt / "
            "KALSHI_PRIVATE_KEY from demo.kalshi.co (not production)."
        ),
        "cash": None,
        "balance_dollars": None,
        "intended": None,
        "position": None,
        "working_orders": [],
        "recent_orders": [],
        "market": None,
    }


def load_snapshot() -> dict:
    ensure_dirs()
    if not KALSHI_NG_STATUS_PATH.exists():
        return disconnected_snapshot()
    try:
        return json.loads(KALSHI_NG_STATUS_PATH.read_text())
    except (OSError, json.JSONDecodeError):
        return disconnected_snapshot(error="Could not read data/paper/kalshi_ng_status.json")


def save_snapshot(payload: dict) -> Path:
    ensure_dirs()
    KALSHI_NG_STATUS_PATH.parent.mkdir(parents=True, exist_ok=True)
    KALSHI_NG_STATUS_PATH.write_text(json.dumps(payload, indent=2, default=str) + "\n")
    return KALSHI_NG_STATUS_PATH


def load_order_log(limit: int = 20) -> list[dict]:
    ensure_dirs()
    if not KALSHI_NG_ORDERS_PATH.exists():
        return []
    df = pd.read_csv(KALSHI_NG_ORDERS_PATH, dtype=str, keep_default_na=False)
    if df.empty:
        return []
    return df.tail(limit).iloc[::-1].to_dict(orient="records")


def append_order(row: dict) -> None:
    ensure_dirs()
    path = KALSHI_NG_ORDERS_PATH
    frame = pd.DataFrame([{col: row.get(col, "") for col in ORDER_COLUMNS}])
    header = not path.exists()
    frame.to_csv(path, mode="a", header=header, index=False)


def dashboard_payload() -> dict:
    snap = load_snapshot()
    snap["recent_orders"] = load_order_log()
    return snap
