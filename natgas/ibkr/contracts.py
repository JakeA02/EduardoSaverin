"""Resolve the front-month NYMEX E-mini NG (QG) contract id."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any

from natgas.config import IBKR_QG_CONID
from natgas.ibkr.client import GatewayClient, IbkrError

SYMBOL = "QG"
EXCHANGE = "NYMEX"


def _yyyymmdd(value: Any) -> date | None:
    if value is None:
        return None
    text = str(value).split("T")[0].replace("-", "")
    if len(text) < 8 or not text[:8].isdigit():
        return None
    return date(int(text[:4]), int(text[4:6]), int(text[6:8]))


def _rows_for_symbol(payload: Any) -> list[dict]:
    if isinstance(payload, dict):
        rows = payload.get(SYMBOL) or payload.get(SYMBOL.lower()) or payload.get("contracts")
        if isinstance(rows, list):
            return [r for r in rows if isinstance(r, dict)]
        if "conid" in payload:
            return [payload]
    if isinstance(payload, list):
        return [r for r in payload if isinstance(r, dict)]
    return []


def resolve_qg_front(
    client: GatewayClient,
    *,
    as_of: date | None = None,
    conid_override: str | None = None,
) -> dict:
    """Return `{conid, symbol, expiry, exchange}` for the nearest unexpired QG."""
    override = (conid_override if conid_override is not None else IBKR_QG_CONID).strip()
    today = as_of or datetime.now(tz=UTC).date()
    if override:
        return {
            "conid": int(override),
            "symbol": SYMBOL,
            "expiry": None,
            "exchange": EXCHANGE,
            "source": "override",
        }

    rows: list[dict] = []
    try:
        rows = _rows_for_symbol(client.get("/trsrv/futures", params={"symbols": SYMBOL}))
    except IbkrError:
        rows = []

    if not rows:
        search = client.get("/iserver/secdef/search", params={"symbol": SYMBOL, "secType": "FUT"})
        if isinstance(search, list):
            for hit in search:
                if not isinstance(hit, dict):
                    continue
                if str(hit.get("symbol") or "").upper() != SYMBOL:
                    continue
                conid = hit.get("conid")
                if conid:
                    rows.append(
                        {
                            "conid": conid,
                            "symbol": SYMBOL,
                            "expirationDate": hit.get("expiry") or hit.get("maturityDate"),
                            "exchange": hit.get("description") or EXCHANGE,
                        }
                    )

    dated = []
    for row in rows:
        expiry = _yyyymmdd(row.get("expirationDate") or row.get("expiry") or row.get("lastTradeDate"))
        conid = row.get("conid") or row.get("conId")
        if conid is None:
            continue
        dated.append((expiry or date.max, int(conid), row, expiry))
    dated.sort(key=lambda item: item[0])
    for expiry_key, conid, row, expiry in dated:
        if expiry is None or expiry >= today:
            return {
                "conid": conid,
                "symbol": SYMBOL,
                "expiry": expiry.isoformat() if expiry else None,
                "exchange": str(row.get("exchange") or EXCHANGE),
                "source": "search",
            }
    raise IbkrError("No unexpired QG futures contract returned by IBKR")
