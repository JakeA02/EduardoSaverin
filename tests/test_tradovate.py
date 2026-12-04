"""Tradovate demo module: demo-host lock, QG sizing, dry-run sync. No network."""

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from natgas.ibkr.sync import order_delta
from natgas.tradovate.client import TradovateError, is_demo_host
from natgas.tradovate.contracts import resolve_qg_front
from natgas.tradovate.sync import pick_account, qg_net_pos, sync_tradovate

ET = ZoneInfo("America/New_York")


class FakeTradovate:
    def __init__(self, routes: dict) -> None:
        self.routes = routes
        self.posts: list[tuple[str, dict | None]] = []
        self.access_token = "t"
        self.auth = {"name": "DEMO1", "accessToken": "t"}
        self.base_url = "https://demo.tradovateapi.com/v1"

    def login(self, *, force: bool = False):
        return self.auth

    def get(self, path: str, params: dict | None = None):
        key = f"GET {path}"
        if key not in self.routes:
            raise TradovateError(f"unexpected {key}")
        return self.routes[key]

    def post(self, path: str, payload: dict | None = None):
        self.posts.append((path, payload))
        key = f"POST {path}"
        if key not in self.routes:
            raise TradovateError(f"unexpected {key}")
        return self.routes[key]


def demo_routes(**extra) -> dict:
    routes = {
        "GET /account/list": [{"id": 9, "name": "DEMO12345", "active": True}],
        "GET /contract/suggest": [{"id": 77, "name": "QGZ26", "contractMaturityId": 1}],
        "GET /position/list": [],
        "GET /cashBalance/list": [{"accountId": 9, "amount": 50_000}],
        "GET /order/list": [],
    }
    routes.update(extra)
    return routes


def test_demo_host() -> None:
    assert is_demo_host("https://demo.tradovateapi.com/v1") is True
    assert is_demo_host("https://live.tradovateapi.com/v1") is False


def test_pick_demo_account(monkeypatch) -> None:
    monkeypatch.setattr("natgas.tradovate.sync.TRADOVATE_ACCOUNT", "")
    row = pick_account(
        [{"id": 1, "name": "LIVE1", "active": True}, {"id": 2, "name": "DEMO9", "active": True}],
        name=None,
    )
    assert row["id"] == 2


def test_resolve_qg_front() -> None:
    contract = resolve_qg_front(FakeTradovate(demo_routes()))
    assert contract["name"] == "QGZ26"
    assert contract["id"] == 77


def test_qg_net_pos() -> None:
    pos = qg_net_pos(
        [{"contractId": 77, "netPos": -1, "netPrice": 3.2}],
        77,
        "QGZ26",
        {77: "QGZ26"},
    )
    assert pos is not None
    assert pos["position"] == -1


def test_order_delta() -> None:
    assert order_delta(1, 0) == ("BUY", 1)
    assert order_delta(0, 1) == ("SELL", 1)


def test_sync_dry_run_does_not_post_order(tmp_path, monkeypatch) -> None:
    from natgas.tradovate import ledger as ledger_mod
    from natgas.tradovate import sync as sync_mod

    monkeypatch.setattr(ledger_mod, "TRADOVATE_STATUS_PATH", tmp_path / "tv.json")
    monkeypatch.setattr(ledger_mod, "TRADOVATE_ORDERS_PATH", tmp_path / "tv.csv")
    monkeypatch.setattr(sync_mod, "append_order", ledger_mod.append_order)
    monkeypatch.setattr(sync_mod, "save_snapshot", ledger_mod.save_snapshot)
    monkeypatch.setattr(
        "natgas.tradovate.sync.intended_position",
        lambda now=None: {
            "week_ending": "2026-11-13",
            "side": "long",
            "n_contracts": 1,
            "signed_qty": 1,
            "reason": "test",
        },
    )
    client = FakeTradovate(
        demo_routes(**{"POST /order/placeorder": {"orderId": 1, "failureReason": "Success"}})
    )
    result = sync_tradovate(submit=False, client=client, now=datetime(2026, 11, 11, 16, tzinfo=ET))
    assert result["dry_run"] is True
    assert result["delta_side"] == "BUY"
    assert not any(path.endswith("placeorder") for path, _ in client.posts)
    assert "dry-run" in (tmp_path / "tv.csv").read_text()


def test_sync_submit_posts_buy(tmp_path, monkeypatch) -> None:
    from natgas.tradovate import ledger as ledger_mod
    from natgas.tradovate import sync as sync_mod

    monkeypatch.setattr(ledger_mod, "TRADOVATE_STATUS_PATH", tmp_path / "tv.json")
    monkeypatch.setattr(ledger_mod, "TRADOVATE_ORDERS_PATH", tmp_path / "tv.csv")
    monkeypatch.setattr(sync_mod, "append_order", ledger_mod.append_order)
    monkeypatch.setattr(sync_mod, "save_snapshot", ledger_mod.save_snapshot)
    monkeypatch.setattr(
        "natgas.tradovate.sync.intended_position",
        lambda now=None: {
            "week_ending": "2026-11-13",
            "side": "long",
            "n_contracts": 1,
            "signed_qty": 1,
            "reason": "test",
        },
    )
    client = FakeTradovate(
        demo_routes(**{"POST /order/placeorder": {"orderId": 42, "failureReason": "Success"}})
    )
    result = sync_tradovate(submit=True, client=client, now=datetime(2026, 11, 11, 16, tzinfo=ET))
    assert result["submitted"] is True
    posted = [p for path, p in client.posts if path.endswith("placeorder")]
    assert posted and posted[0]["action"] == "Buy"
    assert posted[0]["orderQty"] == 1
    assert posted[0]["symbol"] == "QGZ26"
    assert posted[0]["isAutomated"] is True
    assert posted[0]["orderType"] == "Market"


def test_client_refuses_live_without_flag(monkeypatch) -> None:
    from natgas.tradovate.client import TradovateClient

    monkeypatch.setattr("natgas.tradovate.client.TRADOVATE_ALLOW_LIVE", False)
    with pytest.raises(TradovateError, match="not demo"):
        TradovateClient(
            user="u",
            password="p",
            base_url="https://live.tradovateapi.com/v1",
            allow_live=False,
        )
