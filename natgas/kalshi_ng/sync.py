"""Align Kalshi demo KXNATGASW Yes/No with the storage-surprise signal."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any, Protocol

from kalshi_wx.auth import credentials_present
from kalshi_wx.kalshi import (
    KalshiError,
    create_order_v2,
    get_balance,
    is_demo_host,
    list_markets,
    list_orders,
    list_positions,
)
from natgas.config import KALSHI_DEMO_BASE_URL, KALSHI_DEMO_WS_URL, KALSHI_NG_SERIES
from natgas.ibkr.intended import intended_position
from natgas.kalshi_ng.ledger import append_order, dashboard_payload, save_snapshot
from natgas.kalshi_ng.markets import pick_atm_market, quote_cents, taker_limit_cents


class KalshiNgTransport(Protocol):
    base_url: str

    def markets(self, series_ticker: str) -> list[dict[str, Any]]: ...

    def balance(self) -> dict[str, Any]: ...

    def positions(self) -> list[dict[str, Any]]: ...

    def orders(self) -> list[dict[str, Any]]: ...

    def place(
        self,
        *,
        ticker: str,
        side: str,
        count: int,
        limit_price_cents: int,
        client_order_id: str,
    ) -> dict[str, Any]: ...


class LiveKalshiNg:
    def __init__(self, base_url: str | None = None) -> None:
        self.base_url = (base_url or KALSHI_DEMO_BASE_URL).rstrip("/")
        if not is_demo_host(self.base_url):
            raise KalshiError(
                f"Refusing non-demo Kalshi host {self.base_url}. "
                "Use https://external-api.demo.kalshi.co/trade-api/v2"
            )

    def markets(self, series_ticker: str) -> list[dict[str, Any]]:
        return list_markets(
            series_ticker=series_ticker,
            status="open",
            env="demo",
            auth=True,
            base_url=self.base_url,
        )

    def balance(self) -> dict[str, Any]:
        return get_balance(env="demo", base_url=self.base_url)

    def positions(self) -> list[dict[str, Any]]:
        return list_positions(env="demo", base_url=self.base_url)

    def orders(self) -> list[dict[str, Any]]:
        return list_orders(env="demo", base_url=self.base_url, status="resting")

    def place(
        self,
        *,
        ticker: str,
        side: str,
        count: int,
        limit_price_cents: int,
        client_order_id: str,
    ) -> dict[str, Any]:
        return create_order_v2(
            ticker=ticker,
            side=side,  # type: ignore[arg-type]
            count=count,
            limit_price_cents=limit_price_cents,
            client_order_id=client_order_id,
            env="demo",
            base_url=self.base_url,
        )


def _fp(raw: Any) -> float:
    if raw is None or raw == "":
        return 0.0
    try:
        return float(raw)
    except (TypeError, ValueError):
        return 0.0


def _balance_dollars(payload: dict[str, Any]) -> float | None:
    if payload.get("balance_dollars") not in (None, ""):
        try:
            return float(payload["balance_dollars"])
        except (TypeError, ValueError):
            pass
    cents = payload.get("balance")
    if cents is None or cents == "":
        return None
    try:
        return float(cents) / 100.0
    except (TypeError, ValueError):
        return None


def summarize_position(rows: list[dict[str, Any]], event_ticker: str | None) -> dict[str, Any] | None:
    if not event_ticker:
        return None
    yes = 0.0
    no = 0.0
    tickers: list[str] = []
    for row in rows:
        if str(row.get("event_ticker") or "") != event_ticker and str(row.get("ticker") or "").split("-T")[0] != event_ticker:
            continue
        yes += _fp(row.get("yes_count_fp") or row.get("position_fp") or row.get("position"))
        no += _fp(row.get("no_count_fp"))
        ticker = str(row.get("ticker") or "")
        if ticker:
            tickers.append(ticker)
    if yes == 0 and no == 0:
        return None
    side = "yes" if yes >= no else "no"
    return {
        "event_ticker": event_ticker,
        "ticker": tickers[0] if tickers else None,
        "side": side,
        "yes_count": yes,
        "no_count": no,
        "n_contracts": abs(yes) if side == "yes" else abs(no),
    }


def _client_order_id(week: str, side: str) -> str:
    token = uuid.uuid4().hex[:8]
    return f"ng-{week}-{side}-{token}"


def take_snapshot(
    *,
    client: KalshiNgTransport | None = None,
    now: datetime | None = None,
    error: str | None = None,
) -> dict[str, Any]:
    intended = intended_position(now)
    if client is None:
        if not credentials_present():
            snap = {
                "updated_at": datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC"),
                "broker": "kalshi",
                "venue": "kalshi-demo",
                "is_demo": True,
                "connected": False,
                "series": KALSHI_NG_SERIES,
                "ws_url": KALSHI_DEMO_WS_URL,
                "error": error
                or (
                    "Kalshi demo not connected. Set KALSHI_API_KEY_ID and rsa.txt / "
                    "KALSHI_PRIVATE_KEY from demo.kalshi.co (not production)."
                ),
                "cash": None,
                "balance_dollars": None,
                "intended": intended,
                "position": None,
                "working_orders": [],
                "recent_orders": dashboard_payload().get("recent_orders") or [],
                "market": None,
            }
            save_snapshot(snap)
            return snap
        client = LiveKalshiNg()

    try:
        balance = client.balance()
        markets = client.markets(KALSHI_NG_SERIES)
        side = "yes" if (intended.get("signed_qty") or 0) >= 0 else "no"
        market = pick_atm_market(
            markets,
            now=now,
            side=side if intended.get("signed_qty") else "yes",
            require_liquidity=False,
        )
        positions = client.positions()
        orders = client.orders()
        event = (market or {}).get("event_ticker")
        pos = summarize_position(positions, event)
        cash = _balance_dollars(balance)
        working = []
        for row in orders:
            ticker = str(row.get("ticker") or "")
            if event and event not in ticker:
                continue
            working.append(
                {
                    "order_id": row.get("order_id"),
                    "ticker": ticker,
                    "side": row.get("side"),
                    "status": row.get("status"),
                    "quantity": row.get("remaining_count_fp") or row.get("remaining_count") or row.get("count"),
                }
            )
        snap = {
            "updated_at": datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC"),
            "broker": "kalshi",
            "venue": "kalshi-demo",
            "is_demo": is_demo_host(client.base_url),
            "connected": True,
            "series": KALSHI_NG_SERIES,
            "ws_url": KALSHI_DEMO_WS_URL,
            "error": error,
            "cash": cash,
            "balance_dollars": cash,
            "account_name": "Kalshi demo",
            "intended": intended,
            "position": pos,
            "working_orders": working,
            "recent_orders": dashboard_payload().get("recent_orders") or [],
            "market": None
            if market is None
            else {
                "ticker": market.get("ticker"),
                "event_ticker": market.get("event_ticker"),
                "title": market.get("title") or market.get("yes_sub_title"),
                "yes_bid": quote_cents(market.get("yes_bid_dollars")),
                "yes_ask": quote_cents(market.get("yes_ask_dollars")),
                "floor_strike": market.get("floor_strike"),
            },
        }
    except KalshiError as exc:
        snap = {
            "updated_at": datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC"),
            "broker": "kalshi",
            "venue": "kalshi-demo",
            "is_demo": True,
            "connected": False,
            "series": KALSHI_NG_SERIES,
            "ws_url": KALSHI_DEMO_WS_URL,
            "error": str(exc),
            "cash": None,
            "balance_dollars": None,
            "intended": intended,
            "position": None,
            "working_orders": [],
            "recent_orders": dashboard_payload().get("recent_orders") or [],
            "market": None,
        }
    save_snapshot(snap)
    return snap


def sync_kalshi_ng(
    *,
    submit: bool = False,
    client: KalshiNgTransport | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Enter ATM KXNATGASW Yes/No in the EIA window. Do not flatten after the print."""
    if client is None:
        client = LiveKalshiNg()
    intended = intended_position(now)
    snap = take_snapshot(client=client, now=now)
    market = None
    markets = client.markets(KALSHI_NG_SERIES)
    want_side = "yes" if (intended.get("signed_qty") or 0) > 0 else "no"
    market = pick_atm_market(markets, now=now, side=want_side)
    event = (market or {}).get("event_ticker") if market else None
    pos = summarize_position(client.positions(), event)
    current_qty = round((pos or {}).get("n_contracts") or 0)
    desired = int(intended.get("n_contracts") or 0) if (intended.get("signed_qty") or 0) else 0

    note = intended.get("reason") or ""
    action = "hold"
    order_id = ""
    submitted = False
    dry_run = not submit

    if desired == 0:
        action = "skip"
        note = note or "no Kalshi entry outside the window or while flat"
    elif pos is not None:
        action = "skip"
        note = f"already in {event} ({pos.get('side')} {pos.get('n_contracts')})"
    elif market is None:
        action = "skip"
        note = f"no open {KALSHI_NG_SERIES} book on demo for a {want_side} take"
    else:
        limit = taker_limit_cents(market, want_side)
        if limit is None:
            action = "skip"
            note = f"{market.get('ticker')} has no {want_side} ask"
        else:
            action = "buy"
            ticker = str(market["ticker"])
            cid = _client_order_id(str(intended.get("week_ending") or ""), want_side)
            if submit:
                placed = client.place(
                    ticker=ticker,
                    side=want_side,
                    count=desired,
                    limit_price_cents=limit,
                    client_order_id=cid,
                )
                order_id = str(placed.get("order_id") or "")
                submitted = True
                fill = placed.get("fill_count") or placed.get("fill_count_fp") or "0"
                remain = placed.get("remaining_count") or placed.get("remaining_count_fp") or ""
                note = f"Create Order V2 {want_side} {desired} {ticker} @ {limit}¢ fill={fill} remain={remain}"
            else:
                note = (
                    f"dry-run Create Order V2 {want_side} {desired} {market.get('ticker')} "
                    f"@ {limit}¢ (bid YES if long, sell YES if short)"
                )

    append_order(
        {
            "ts": datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC"),
            "week_ending": intended.get("week_ending") or "",
            "action": action,
            "side": want_side if desired else (intended.get("side") or "flat"),
            "quantity": desired,
            "ticker": (market or {}).get("ticker") or "",
            "event_ticker": event or "",
            "order_id": order_id,
            "status": "submitted" if submitted else ("dry-run" if dry_run and action == "buy" else action),
            "dry_run": str(dry_run).lower(),
            "note": note,
        }
    )
    snap = take_snapshot(client=client, now=now)
    return {
        "intended": intended,
        "desired_qty": desired,
        "current_qty": current_qty,
        "side": want_side if desired else "flat",
        "ticker": (market or {}).get("ticker"),
        "event_ticker": event,
        "action": action,
        "submitted": submitted,
        "dry_run": dry_run,
        "note": note,
        "order_id": order_id,
        "snapshot": snap,
    }
