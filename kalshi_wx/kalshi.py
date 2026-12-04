"""Kalshi Trade API. Public GETs plus authenticated demo writes (Create Order V2).

Write path matches kalshi/client.ts: POST /portfolio/events/orders with single-book
bid/ask and fixed-point dollar prices. Legacy /portfolio/orders writes are 410 Gone.
"""

from __future__ import annotations

import time
from typing import Any, Literal
from urllib.parse import urlparse

import requests

from kalshi_wx.auth import auth_headers, signing_path
from kalshi_wx.config import KALSHI_ALLOW_LIVE, KALSHI_DEMO_BASE_URL, KALSHI_PROD_BASE_URL

_TIMEOUT = 30
_MAX_ATTEMPTS = 5

KalshiEnv = Literal["demo", "production"]


class KalshiError(RuntimeError):
    def __init__(self, message: str, *, status: int | None = None, body: str = ""):
        super().__init__(message)
        self.status = status
        self.body = body


def is_demo_host(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return host.endswith(".demo.kalshi.co") or host == "demo-api.kalshi.co"


def base_url_for(env: KalshiEnv) -> str:
    return KALSHI_DEMO_BASE_URL if env == "demo" else KALSHI_PROD_BASE_URL


def cents_to_dollars(cents: int) -> str:
    return f"{cents / 100:.4f}"


def kalshi_request(
    path: str,
    *,
    method: str = "GET",
    params: dict[str, Any] | None = None,
    body: Any | None = None,
    auth: bool = False,
    env: KalshiEnv = "production",
    base_url: str | None = None,
    allow_live: bool | None = None,
) -> dict[str, Any]:
    url_base = (base_url or base_url_for(env)).rstrip("/")
    live_ok = KALSHI_ALLOW_LIVE if allow_live is None else allow_live
    if env == "demo" and not is_demo_host(url_base) and not live_ok:
        raise KalshiError(
            f"Refusing non-demo Kalshi host {url_base}. "
            "Demo keys only work on *.demo.kalshi.co. Set KALSHI_ALLOW_LIVE=1 to override."
        )

    rel = path if path.startswith("/") else f"/{path}"
    url = f"{url_base}{rel}"
    headers = {"Accept": "application/json", "Content-Type": "application/json"}
    if auth:
        headers.update(auth_headers(method, signing_path(url_base, rel)))

    last: Exception | None = None
    is_write = method.upper() not in {"GET", "HEAD"}
    for attempt in range(_MAX_ATTEMPTS):
        try:
            resp = requests.request(
                method.upper(),
                url,
                params=params,
                json=body if body is not None else None,
                headers=headers,
                timeout=_TIMEOUT,
            )
        except requests.RequestException as exc:
            last = exc
            if is_write:
                raise KalshiError(f"Network error on write: {exc}") from exc
            time.sleep(0.4 * (attempt + 1))
            continue
        if resp.status_code == 429:
            last = KalshiError(f"429 {path}", status=429, body=resp.text)
            time.sleep(0.8 * (attempt + 1))
            continue
        if resp.status_code >= 500:
            last = KalshiError(
                f"{resp.status_code} {path}: {resp.text[:200]}",
                status=resp.status_code,
                body=resp.text,
            )
            if is_write:
                raise last
            time.sleep(0.4 * (attempt + 1))
            continue
        if not resp.ok:
            raise KalshiError(
                f"{resp.status_code} {path}: {resp.text[:300]}",
                status=resp.status_code,
                body=resp.text,
            )
        if not resp.content:
            return {}
        data = resp.json()
        if not isinstance(data, dict):
            raise KalshiError(f"Unexpected payload for {path}")
        return data
    raise last if last else KalshiError(f"request failed: {path}")


def kalshi_get(path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    return kalshi_request(path, params=params, env="production", auth=False)


def list_markets(
    *,
    series_ticker: str,
    status: str = "open",
    limit: int = 200,
    env: KalshiEnv = "production",
    auth: bool = False,
    base_url: str | None = None,
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    cursor: str | None = None
    for _ in range(20):
        params: dict[str, Any] = {
            "series_ticker": series_ticker,
            "status": status,
            "limit": limit,
        }
        if cursor:
            params["cursor"] = cursor
        data = kalshi_request(
            "/markets",
            params=params,
            env=env,
            auth=auth,
            base_url=base_url,
        )
        batch = data.get("markets") or []
        out.extend(batch)
        cursor = data.get("cursor") or None
        if not cursor or not batch:
            break
        time.sleep(0.12)
    return out


def get_market(
    ticker: str,
    *,
    env: KalshiEnv = "production",
    auth: bool = False,
    base_url: str | None = None,
) -> dict[str, Any]:
    data = kalshi_request(
        f"/markets/{ticker}",
        env=env,
        auth=auth or env == "demo",
        base_url=base_url,
    )
    market = data.get("market")
    if not isinstance(market, dict):
        raise KalshiError(f"No market payload for {ticker}")
    return market


def get_balance(*, env: KalshiEnv = "demo", base_url: str | None = None) -> dict[str, Any]:
    return kalshi_request("/portfolio/balance", auth=True, env=env, base_url=base_url)


def list_positions(*, env: KalshiEnv = "demo", base_url: str | None = None) -> list[dict[str, Any]]:
    data = kalshi_request("/portfolio/positions", auth=True, env=env, base_url=base_url)
    return list(data.get("market_positions") or data.get("positions") or [])


def list_orders(*, env: KalshiEnv = "demo", base_url: str | None = None, status: str | None = None) -> list[dict[str, Any]]:
    params: dict[str, Any] = {}
    if status:
        params["status"] = status
    data = kalshi_request(
        "/portfolio/orders",
        params=params or None,
        auth=True,
        env=env,
        base_url=base_url,
    )
    return list(data.get("orders") or [])


def create_order_v2(
    *,
    ticker: str,
    side: Literal["yes", "no"],
    count: float,
    limit_price_cents: int,
    client_order_id: str,
    env: KalshiEnv = "demo",
    base_url: str | None = None,
    time_in_force: str = "good_till_canceled",
) -> dict[str, Any]:
    """Place an event-market order. Buy NO == sell YES at (100 − no price)."""
    book_side = "bid" if side == "yes" else "ask"
    price_cents = limit_price_cents if side == "yes" else 100 - limit_price_cents
    body = {
        "ticker": ticker,
        "client_order_id": client_order_id,
        "side": book_side,
        "count": f"{float(count):.2f}",
        "price": cents_to_dollars(price_cents),
        "time_in_force": time_in_force,
        "self_trade_prevention_type": "taker_at_cross",
    }
    return kalshi_request(
        "/portfolio/events/orders",
        method="POST",
        body=body,
        auth=True,
        env=env,
        base_url=base_url,
    )
