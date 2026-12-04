"""Brokerage session + paper-account lock.

The Client Portal Gateway has no live/paper slider. The only safe signal is
the account the gateway is actually logged into (`/iserver/accounts`).
"""

from __future__ import annotations

from typing import Any

from natgas.config import IBKR_ACCOUNT_ID
from natgas.ibkr.client import GatewayClient, IbkrError


def _as_dict(payload: Any) -> dict:
    if isinstance(payload, dict):
        return payload
    if isinstance(payload, list) and payload and isinstance(payload[0], dict):
        return payload[0]
    return {}


def _is_paper_account(account_id: str, is_paper: bool | None) -> bool | None:
    if is_paper is True:
        return True
    if is_paper is False:
        return False
    if account_id.upper().startswith("DU"):
        return True
    return None


def ensure_paper_session(
    client: GatewayClient,
    *,
    account_id: str | None = None,
) -> dict:
    """Tickle, init brokerage session, and refuse anything that is not paper `account_id`."""
    expected = (account_id or IBKR_ACCOUNT_ID).strip()
    if not expected:
        raise IbkrError("IBKR_ACCOUNT_ID is empty")

    try:
        client.get("/tickle")
    except IbkrError:
        pass

    status = _as_dict(client.get("/iserver/auth/status"))
    if not status.get("authenticated"):
        init = _as_dict(
            client.post("/iserver/auth/ssodh/init", {"publish": True, "compete": True})
        )
        inner = init.get("success", init)
        if isinstance(inner, dict) and "value" in inner:
            inner = inner["value"]
        status = _as_dict(inner) or status

    if not status.get("authenticated"):
        raise IbkrError(
            "Gateway is up but not authenticated. Local: open https://localhost:5000 "
            f"and log in with the paper username for {expected}. "
            "Remote: IBeam on Fly may be waiting for an IBKR Mobile confirm."
        )

    accounts = _as_dict(client.get("/iserver/accounts"))
    selected = str(accounts.get("selectedAccount") or "").strip()
    is_paper = accounts.get("isPaper")
    if isinstance(is_paper, str):
        is_paper = is_paper.strip().lower() in {"true", "1", "yes"}
    paper = _is_paper_account(selected, is_paper if isinstance(is_paper, bool) else None)

    if paper is False:
        raise IbkrError(
            f"Refusing IBKR session: selected account {selected or '(none)'} is live. "
            f"Log the Client Portal Gateway into paper {expected}."
        )
    if paper is None:
        raise IbkrError(
            f"Refusing IBKR session: cannot confirm paper for {selected or '(none)'}. "
            f"Expected paper account {expected}."
        )
    if selected != expected:
        raise IbkrError(
            f"Refusing IBKR session: selected {selected or '(none)'}, expected paper {expected}."
        )

    return {
        "account_id": selected,
        "is_paper": True,
        "authenticated": True,
        "connected": bool(status.get("connected", True)),
        "competing": bool(status.get("competing", False)),
        "accounts": accounts.get("accounts") or [selected],
    }
