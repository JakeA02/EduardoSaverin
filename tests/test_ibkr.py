"""IBKR paper module: paper-account lock, QG sizing, dry-run sync. No gateway required."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from natgas.calendar import report_release_datetime
from natgas.ibkr.client import GatewayClient, IbkrError
from natgas.ibkr.contracts import resolve_qg_front
from natgas.ibkr.intended import entry_window, intended_position, signed_qty
from natgas.ibkr.orders import confirm_replies, extract_order_id, needs_confirmation
from natgas.ibkr.session import ensure_paper_session
from natgas.ibkr.sync import order_delta, qg_signed_position, sync_ibkr
from natgas.signal.translate import build_signal

ET = ZoneInfo("America/New_York")
PAPER = "DUR366397"


class FakeGateway:
    def __init__(self, routes: dict) -> None:
        self.routes = routes
        self.posts: list[tuple[str, dict | None]] = []

    def get(self, path: str, params: dict | None = None):
        return self._lookup("GET", path)

    def post(self, path: str, payload: dict | list | None = None, params: dict | None = None):
        self.posts.append((path, payload if isinstance(payload, dict) else None))
        return self._lookup("POST", path)

    def _lookup(self, method: str, path: str):
        key = f"{method} {path}"
        if key not in self.routes:
            raise IbkrError(f"unexpected {key}")
        value = self.routes[key]
        if isinstance(value, Exception):
            raise value
        return value


def paper_routes(**extra) -> dict:
    routes = {
        "GET /tickle": {"iserver": {"authStatus": {"authenticated": True}}},
        "GET /iserver/auth/status": {"authenticated": True, "connected": True, "competing": False},
        "GET /iserver/accounts": {
            "accounts": [PAPER],
            "selectedAccount": PAPER,
            "isPaper": True,
        },
        "GET /trsrv/futures": {
            "QG": [{"conid": 555, "expirationDate": 20261228, "exchange": "NYMEX"}]
        },
        "GET /portfolio/DUR366397/summary": [
            {"tag": "netliquidation", "amount": 1_000_000},
            {"tag": "excessliquidity", "amount": 900_000},
            {"tag": "buyingpower", "amount": 2_000_000},
        ],
        "GET /portfolio/DUR366397/positions/0": [
            {"conid": 555, "ticker": "QG", "position": 0, "mktPrice": 3.2, "unrealizedPnl": 0}
        ],
        "GET /iserver/account/orders": {"orders": []},
    }
    routes.update(extra)
    return routes


def test_local_gateway_skips_tls_and_token() -> None:
    client = GatewayClient(base_url="https://localhost:5000", token="")
    assert client.session.verify is False
    assert "Authorization" not in client.session.headers


def test_remote_gateway_requires_token() -> None:
    with pytest.raises(IbkrError, match="IBKR_GATEWAY_TOKEN"):
        GatewayClient(base_url="https://eduardo-ibkr.fly.dev", token="")


def test_remote_gateway_sends_bearer() -> None:
    client = GatewayClient(base_url="https://eduardo-ibkr.fly.dev", token="s3cret")
    assert client.session.verify is True
    assert client.session.headers["Authorization"] == "Bearer s3cret"


def test_signed_qty_matches_signal() -> None:
    assert signed_qty("flat", 0) == 0
    assert signed_qty("long", 1) == 1
    assert signed_qty("short", 2) == -2
    assert signed_qty("long", 9) == 2


def test_order_delta_and_cap() -> None:
    assert order_delta(1, 0) == ("BUY", 1)
    assert order_delta(-1, 0) == ("SELL", 1)
    assert order_delta(1, 1) == (None, 0)
    assert order_delta(0, -1) == ("BUY", 1)
    assert order_delta(9, 0) == ("BUY", 2)  # never more than MAX_CONTRACTS


def test_paper_session_rejects_live() -> None:
    client = FakeGateway(
        paper_routes(
            **{
                "GET /iserver/accounts": {
                    "accounts": ["U1234567"],
                    "selectedAccount": "U1234567",
                    "isPaper": False,
                }
            }
        )
    )
    with pytest.raises(IbkrError, match="live"):
        ensure_paper_session(client, account_id=PAPER)


def test_paper_session_rejects_wrong_account() -> None:
    client = FakeGateway(
        paper_routes(
            **{
                "GET /iserver/accounts": {
                    "accounts": ["DU000000"],
                    "selectedAccount": "DU000000",
                    "isPaper": True,
                }
            }
        )
    )
    with pytest.raises(IbkrError, match="expected paper"):
        ensure_paper_session(client, account_id=PAPER)


def test_paper_session_accepts_dur() -> None:
    session = ensure_paper_session(FakeGateway(paper_routes()), account_id=PAPER)
    assert session["account_id"] == PAPER
    assert session["is_paper"] is True


def test_resolve_qg_front_picks_unexpired() -> None:
    contract = resolve_qg_front(FakeGateway(paper_routes()), as_of=datetime(2026, 11, 17, tzinfo=ET).date())
    assert contract["conid"] == 555
    assert contract["expiry"] == "2026-12-28"


def test_confirm_then_extract_order_id() -> None:
    client = FakeGateway(
        {
            "POST /iserver/reply/abc": [{"order_id": "99", "order_status": "Submitted"}],
        }
    )
    questions = [{"id": "abc", "message": ["confirm this paper order?"]}]
    assert needs_confirmation(questions) == ["abc"]
    done = confirm_replies(client, questions)
    assert extract_order_id(done) == "99"


def test_qg_position_from_portfolio() -> None:
    pos = qg_signed_position(
        [{"conid": 555, "ticker": "QG", "position": -1, "unrealizedPnl": 40}],
        555,
    )
    assert pos is not None
    assert pos["position"] == -1.0


def test_intended_flat_outside_window(monkeypatch) -> None:
    week = datetime(2026, 11, 13, tzinfo=ET).date()  # Friday
    release = report_release_datetime(week)
    start, _ = entry_window(week, release)
    early = start - timedelta(hours=1)

    monkeypatch.setattr("natgas.ibkr.intended.current_target_week", lambda now=None: week)
    monkeypatch.setattr(
        "natgas.ibkr.intended._latest_pred_consensus",
        lambda w: (53.7, 66.0),
    )
    monkeypatch.setattr("natgas.ibkr.intended.load_ledger", lambda: __import__("pandas").DataFrame())
    monkeypatch.setattr("natgas.ibkr.intended.consecutive_losses", lambda ledger: 0)

    before = intended_position(now=early)
    assert before["signed_qty"] == 0
    assert before["in_window"] is False

    inside = intended_position(now=start.replace(hour=12))
    assert inside["signed_qty"] == 1  # 53.7 - 66 = -12.3 → long 1
    assert inside["side"] == "long"

    after = intended_position(now=release.replace(hour=11))
    assert after["signed_qty"] == 0


def test_signal_same_as_settlement_book() -> None:
    sig = build_signal(53.7, 66.0)
    assert sig.side == "long"
    assert sig.n_contracts == 1


def test_sync_dry_run_does_not_post_order(tmp_path, monkeypatch) -> None:
    from natgas.ibkr import ledger as ledger_mod
    from natgas.ibkr import sync as sync_mod

    monkeypatch.setattr(ledger_mod, "IBKR_STATUS_PATH", tmp_path / "ibkr_status.json")
    monkeypatch.setattr(ledger_mod, "IBKR_ORDERS_PATH", tmp_path / "ibkr_orders.csv")
    monkeypatch.setattr(sync_mod, "append_order", ledger_mod.append_order)
    monkeypatch.setattr(sync_mod, "save_snapshot", ledger_mod.save_snapshot)
    monkeypatch.setattr(
        "natgas.ibkr.sync.intended_position",
        lambda now=None: {
            "week_ending": "2026-11-13",
            "side": "long",
            "n_contracts": 1,
            "signed_qty": 1,
            "reason": "test",
        },
    )
    client = FakeGateway(
        paper_routes(
            **{
                "POST /iserver/account/DUR366397/orders": [{"order_id": "should-not-fire"}],
            }
        )
    )
    result = sync_ibkr(submit=False, client=client, now=datetime(2026, 11, 11, 16, tzinfo=ET))
    assert result["dry_run"] is True
    assert result["delta_side"] == "BUY"
    assert result["delta_qty"] == 1
    assert not any(path.endswith("/orders") for path, _ in client.posts)
    log = (tmp_path / "ibkr_orders.csv").read_text()
    assert "dry-run" in log


def test_sync_submit_posts_buy(tmp_path, monkeypatch) -> None:
    from natgas.ibkr import ledger as ledger_mod
    from natgas.ibkr import sync as sync_mod

    monkeypatch.setattr(ledger_mod, "IBKR_STATUS_PATH", tmp_path / "ibkr_status.json")
    monkeypatch.setattr(ledger_mod, "IBKR_ORDERS_PATH", tmp_path / "ibkr_orders.csv")
    monkeypatch.setattr(sync_mod, "append_order", ledger_mod.append_order)
    monkeypatch.setattr(sync_mod, "save_snapshot", ledger_mod.save_snapshot)
    monkeypatch.setattr(
        "natgas.ibkr.sync.intended_position",
        lambda now=None: {
            "week_ending": "2026-11-13",
            "side": "long",
            "n_contracts": 1,
            "signed_qty": 1,
            "reason": "test",
        },
    )
    client = FakeGateway(
        paper_routes(
            **{
                "POST /iserver/account/DUR366397/orders": [{"order_id": "42", "order_status": "Submitted"}],
            }
        )
    )
    result = sync_ibkr(submit=True, client=client, now=datetime(2026, 11, 11, 16, tzinfo=ET))
    assert result["submitted"] is True
    posted = [payload for path, payload in client.posts if path.endswith("/orders")]
    assert posted and posted[0]["orders"][0]["side"] == "BUY"
    assert posted[0]["orders"][0]["acctId"] == PAPER
    assert posted[0]["orders"][0]["quantity"] == 1
