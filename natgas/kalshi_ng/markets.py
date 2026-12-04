"""Pick an ATM KXNATGASW Yes/No from Kalshi market payloads."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any


def quote_cents(raw: Any) -> int | None:
    if raw is None or raw == "":
        return None
    try:
        n = float(raw)
    except (TypeError, ValueError):
        return None
    if n > 1.0001:
        n = n / 100.0
    cents = round(n * 100)
    if cents <= 0 or cents >= 100:
        return None
    return cents


def market_mid_cents(market: dict[str, Any]) -> int | None:
    bid = quote_cents(market.get("yes_bid_dollars"))
    ask = quote_cents(market.get("yes_ask_dollars"))
    if bid is None and ask is None:
        return None
    if bid is None:
        return ask
    if ask is None:
        return bid
    return round((bid + ask) / 2)


def _parse_close(raw: Any) -> datetime | None:
    if not raw:
        return None
    text = str(raw).replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def taker_limit_cents(market: dict[str, Any], side: str) -> int | None:
    """Limit (in cents of the YES or NO contract) that crosses the book."""
    if side == "yes":
        return quote_cents(market.get("yes_ask_dollars"))
    no_ask = quote_cents(market.get("no_ask_dollars"))
    if no_ask is not None:
        return no_ask
    yes_bid = quote_cents(market.get("yes_bid_dollars"))
    if yes_bid is None:
        return None
    return 100 - yes_bid


def pick_atm_market(
    markets: list[dict[str, Any]],
    *,
    now: datetime | None = None,
    side: str = "yes",
    require_liquidity: bool = True,
) -> dict[str, Any] | None:
    """Nearest-expiring open event, then the strike whose YES mid is closest to 50¢.

    When ``require_liquidity`` is false (dashboard snapshots), fall back to the median
    floor strike if the demo book has no two-sided quotes.
    """
    now = now or datetime.now(tz=UTC)
    if now.tzinfo is None:
        now = now.replace(tzinfo=UTC)
    now = now.astimezone(UTC)

    by_event: dict[str, list[dict[str, Any]]] = {}
    event_close: dict[str, datetime] = {}
    for market in markets:
        ticker = str(market.get("ticker") or "")
        if not ticker:
            continue
        status = str(market.get("status") or "").lower()
        if status and status not in {"open", "active"}:
            continue
        close = _parse_close(market.get("close_time") or market.get("expiration_time"))
        if close is not None and close <= now:
            continue
        event = str(market.get("event_ticker") or ticker.rsplit("-", 1)[0])
        by_event.setdefault(event, []).append(market)
        if close is not None:
            prev = event_close.get(event)
            if prev is None or close < prev:
                event_close[event] = close

    if not by_event:
        return None

    if event_close:
        event = min(event_close, key=event_close.get)  # type: ignore[arg-type]
    else:
        event = min(by_event)

    ranked: list[tuple[int, dict[str, Any]]] = []
    for market in by_event[event]:
        mid = market_mid_cents(market)
        if mid is None:
            continue
        if taker_limit_cents(market, side) is None:
            continue
        ranked.append((abs(mid - 50), market))
    if ranked:
        ranked.sort(key=lambda item: (item[0], str(item[1].get("ticker") or "")))
        return ranked[0][1]
    if require_liquidity:
        return None
    illiquid = [m for m in by_event[event] if m.get("floor_strike") is not None]
    if illiquid:
        illiquid.sort(key=lambda m: float(m["floor_strike"]))
        return illiquid[len(illiquid) // 2]
    return by_event[event][0] if by_event[event] else None
