"""Kalshi demo NG module: demo-host lock, ATM pick, V2 order body, dry-run sync."""

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from kalshi_wx.auth import sign_request, signing_path
from kalshi_wx.kalshi import KalshiError, create_order_v2, is_demo_host, kalshi_request
from natgas.kalshi_ng.markets import pick_atm_market, taker_limit_cents
from natgas.kalshi_ng.sync import LiveKalshiNg, sync_kalshi_ng

ET = ZoneInfo("America/New_York")


class FakeKalshiNg:
    def __init__(self, markets: list[dict] | None = None, positions: list[dict] | None = None) -> None:
        self.base_url = "https://external-api.demo.kalshi.co/trade-api/v2"
        self._markets = markets if markets is not None else [atm_market()]
        self._positions = positions if positions is not None else []
        self._orders: list[dict] = []
        self.posts: list[dict] = []

    def markets(self, series_ticker: str) -> list[dict]:
        return list(self._markets)

    def balance(self) -> dict:
        return {"balance": 1_000_000, "balance_dollars": "10000.00"}

    def positions(self) -> list[dict]:
        return list(self._positions)

    def orders(self) -> list[dict]:
        return list(self._orders)

    def place(self, **kwargs) -> dict:
        self.posts.append(kwargs)
        return {
            "order_id": "ord-1",
            "client_order_id": kwargs["client_order_id"],
            "fill_count": "1.00",
            "remaining_count": "0.00",
            "ts_ms": 1,
        }


def atm_market(**extra) -> dict:
    row = {
        "ticker": "KXNATGASW-26NOV2017-T3.499",
        "event_ticker": "KXNATGASW-26NOV2017",
        "title": "Will the natural gas close price be above 3.499 USD/MMBtu?",
        "yes_sub_title": "Above $3.499",
        "yes_bid_dollars": "0.4800",
        "yes_ask_dollars": "0.5200",
        "no_bid_dollars": "0.4800",
        "no_ask_dollars": "0.5200",
        "floor_strike": 3.499,
        "status": "active",
        "close_time": "2026-11-20T22:00:00Z",
    }
    row.update(extra)
    return row


def intended_long():
    return {
        "week_ending": "2026-11-13",
        "side": "long",
        "n_contracts": 1,
        "signed_qty": 1,
        "reason": "test long",
    }


def intended_short():
    return {
        "week_ending": "2026-11-13",
        "side": "short",
        "n_contracts": 2,
        "signed_qty": -2,
        "reason": "test short",
    }


def _patch_ledger(monkeypatch, tmp_path):
    from natgas.kalshi_ng import ledger as ledger_mod
    from natgas.kalshi_ng import sync as sync_mod

    monkeypatch.setattr(ledger_mod, "KALSHI_NG_STATUS_PATH", tmp_path / "kn.json")
    monkeypatch.setattr(ledger_mod, "KALSHI_NG_ORDERS_PATH", tmp_path / "kn.csv")
    monkeypatch.setattr(sync_mod, "append_order", ledger_mod.append_order)
    monkeypatch.setattr(sync_mod, "save_snapshot", ledger_mod.save_snapshot)
    monkeypatch.setattr(sync_mod, "dashboard_payload", ledger_mod.dashboard_payload)


def test_demo_hosts() -> None:
    assert is_demo_host("https://external-api.demo.kalshi.co/trade-api/v2") is True
    assert is_demo_host("https://demo-api.kalshi.co/trade-api/v2") is True
    assert is_demo_host("wss://demo-api.kalshi.co/trade-api/ws/v2") is True
    assert is_demo_host("https://external-api.kalshi.com/trade-api/v2") is False


def test_signing_path_strips_query() -> None:
    path = signing_path(
        "https://external-api.demo.kalshi.co/trade-api/v2",
        "/portfolio/orders?limit=5",
    )
    assert path == "/trade-api/v2/portfolio/orders"


def test_sign_request_roundtrip() -> None:
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding, rsa

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    sig = sign_request(pem, "1700000000000", "POST", "/trade-api/v2/portfolio/events/orders")
    assert key.public_key().verify(
        __import__("base64").b64decode(sig),
        b"1700000000000POST/trade-api/v2/portfolio/events/orders",
        padding.PSS(mgf=padding.MGF1(hashes.SHA256()), salt_length=padding.PSS.DIGEST_LENGTH),
        hashes.SHA256(),
    ) is None


def test_create_order_v2_yes_is_bid(monkeypatch) -> None:
    captured: dict = {}

    def fake_request(path, **kwargs):
        captured["path"] = path
        captured.update(kwargs)
        return {"order_id": "x", "fill_count": "0.00", "remaining_count": "1.00", "ts_ms": 1}

    monkeypatch.setattr("kalshi_wx.kalshi.kalshi_request", fake_request)
    create_order_v2(
        ticker="KXNATGASW-26NOV2017-T3.499",
        side="yes",
        count=1,
        limit_price_cents=52,
        client_order_id="ng-2026-11-13-yes-abcd1234",
    )
    assert captured["path"] == "/portfolio/events/orders"
    assert captured["method"] == "POST"
    assert captured["body"]["side"] == "bid"
    assert captured["body"]["price"] == "0.5200"
    assert captured["body"]["count"] == "1.00"
    assert captured["body"]["time_in_force"] == "good_till_canceled"
    assert captured["body"]["self_trade_prevention_type"] == "taker_at_cross"


def test_create_order_v2_no_is_sell_yes(monkeypatch) -> None:
    captured: dict = {}

    def fake_request(path, **kwargs):
        captured["body"] = kwargs["body"]
        return {"order_id": "x", "fill_count": "0.00", "remaining_count": "2.00", "ts_ms": 1}

    monkeypatch.setattr("kalshi_wx.kalshi.kalshi_request", fake_request)
    create_order_v2(
        ticker="KXNATGASW-26NOV2017-T3.499",
        side="no",
        count=2,
        limit_price_cents=52,
        client_order_id="ng-2026-11-13-no-abcd1234",
    )
    assert captured["body"]["side"] == "ask"
    assert captured["body"]["price"] == "0.4800"
    assert captured["body"]["count"] == "2.00"


def test_request_refuses_prod_when_env_demo() -> None:
    with pytest.raises(KalshiError, match="non-demo"):
        kalshi_request(
            "/portfolio/balance",
            env="demo",
            base_url="https://external-api.kalshi.com/trade-api/v2",
            allow_live=False,
        )


def test_live_client_refuses_prod() -> None:
    with pytest.raises(KalshiError, match="non-demo"):
        LiveKalshiNg(base_url="https://external-api.kalshi.com/trade-api/v2")


def test_pick_atm_illiquid_fallback() -> None:
    wide = atm_market(
        ticker="KXNATGASW-26DEC1117-T5.499",
        event_ticker="KXNATGASW-26DEC1117",
        close_time="2026-12-11T22:00:00Z",
        yes_bid_dollars="0.0000",
        yes_ask_dollars="0.0000",
        no_bid_dollars="1.0000",
        no_ask_dollars="1.0000",
        floor_strike=5.499,
    )
    picked = pick_atm_market(
        [wide],
        now=datetime(2026, 12, 4, 16, tzinfo=ET),
        require_liquidity=False,
    )
    assert picked is not None
    assert picked["ticker"] == wide["ticker"]
    assert pick_atm_market([wide], now=datetime(2026, 12, 4, 16, tzinfo=ET)) is None


def test_pick_atm_nearest_fifty() -> None:
    cheap = atm_market(ticker="KXNATGASW-26NOV2017-T5.899", floor_strike=5.899, yes_bid_dollars="0.0100", yes_ask_dollars="0.0200", no_bid_dollars="0.9800", no_ask_dollars="0.9900")
    atm = atm_market()
    far = atm_market(
        ticker="KXNATGASW-26DEC0417-T3.499",
        event_ticker="KXNATGASW-26DEC0417",
        close_time="2026-12-04T22:00:00Z",
        yes_bid_dollars="0.4900",
        yes_ask_dollars="0.5100",
    )
    picked = pick_atm_market([cheap, atm, far], now=datetime(2026, 11, 11, 16, tzinfo=ET), side="yes")
    assert picked is not None
    assert picked["ticker"] == "KXNATGASW-26NOV2017-T3.499"
    assert taker_limit_cents(picked, "yes") == 52
    assert taker_limit_cents(picked, "no") == 52


def test_sync_dry_run_does_not_place(tmp_path, monkeypatch) -> None:
    from natgas.kalshi_ng import sync as sync_mod

    _patch_ledger(monkeypatch, tmp_path)
    monkeypatch.setattr(sync_mod, "intended_position", lambda now=None: intended_long())
    client = FakeKalshiNg()
    result = sync_kalshi_ng(submit=False, client=client, now=datetime(2026, 11, 11, 16, tzinfo=ET))
    assert result["dry_run"] is True
    assert result["action"] == "buy"
    assert result["side"] == "yes"
    assert client.posts == []
    assert "dry-run" in (tmp_path / "kn.csv").read_text()


def test_sync_submit_buys_yes(tmp_path, monkeypatch) -> None:
    from natgas.kalshi_ng import sync as sync_mod

    _patch_ledger(monkeypatch, tmp_path)
    monkeypatch.setattr(sync_mod, "intended_position", lambda now=None: intended_long())
    client = FakeKalshiNg()
    result = sync_kalshi_ng(submit=True, client=client, now=datetime(2026, 11, 11, 16, tzinfo=ET))
    assert result["submitted"] is True
    assert client.posts[0]["side"] == "yes"
    assert client.posts[0]["count"] == 1
    assert client.posts[0]["ticker"] == "KXNATGASW-26NOV2017-T3.499"
    assert client.posts[0]["limit_price_cents"] == 52


def test_sync_submit_buys_no_when_short(tmp_path, monkeypatch) -> None:
    from natgas.kalshi_ng import sync as sync_mod

    _patch_ledger(monkeypatch, tmp_path)
    monkeypatch.setattr(sync_mod, "intended_position", lambda now=None: intended_short())
    client = FakeKalshiNg()
    result = sync_kalshi_ng(submit=True, client=client, now=datetime(2026, 11, 11, 16, tzinfo=ET))
    assert result["side"] == "no"
    assert client.posts[0]["side"] == "no"
    assert client.posts[0]["count"] == 2


def test_sync_skips_existing_position(tmp_path, monkeypatch) -> None:
    from natgas.kalshi_ng import sync as sync_mod

    _patch_ledger(monkeypatch, tmp_path)
    monkeypatch.setattr(sync_mod, "intended_position", lambda now=None: intended_long())
    client = FakeKalshiNg(
        positions=[
            {
                "ticker": "KXNATGASW-26NOV2017-T3.499",
                "event_ticker": "KXNATGASW-26NOV2017",
                "yes_count_fp": "1.00",
                "no_count_fp": "0.00",
            }
        ]
    )
    result = sync_kalshi_ng(submit=True, client=client, now=datetime(2026, 11, 11, 16, tzinfo=ET))
    assert result["action"] == "skip"
    assert client.posts == []
