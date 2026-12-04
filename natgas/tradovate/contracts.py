"""Resolve the front-month QG contract on Tradovate."""

from __future__ import annotations

from natgas.config import TRADOVATE_SYMBOL
from natgas.tradovate.client import TradovateClient, TradovateError


def _qg_name(name: str) -> bool:
    token = name.upper().replace(" ", "").replace(".", "")
    return token.startswith("QG") and "UNG" not in token


def resolve_qg_front(client: TradovateClient, symbol: str | None = None) -> dict:
    """Return {id, name} for the front QG. Override with TRADOVATE_SYMBOL if set."""
    wanted = (symbol or TRADOVATE_SYMBOL or "QG").strip()
    rows = client.get("/contract/suggest", params={"t": wanted, "l": 20}) or []
    if not isinstance(rows, list):
        rows = []
    matches = [r for r in rows if isinstance(r, dict) and _qg_name(str(r.get("name") or ""))]
    if wanted.upper() != "QG":
        exact = [
            r
            for r in matches
            if str(r.get("name") or "").upper().replace(".", "") == wanted.upper().replace(".", "")
        ]
        if exact:
            matches = exact
    if not matches:
        raise TradovateError(
            f"No QG contract from Tradovate suggest ({wanted!r}). "
            "Set TRADOVATE_SYMBOL to a tradable name like QGZ26."
        )
    row = matches[0]
    return {
        "id": row.get("id"),
        "name": str(row["name"]),
        "contractMaturityId": row.get("contractMaturityId"),
    }


def contract_name(client: TradovateClient, contract_id: int | None, cache: dict[int, str]) -> str:
    if contract_id is None:
        return ""
    if contract_id in cache:
        return cache[contract_id]
    row = client.get("/contract/item", params={"id": contract_id}) or {}
    name = str(row.get("name") or "")
    cache[contract_id] = name
    return name
