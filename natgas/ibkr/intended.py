"""Map the storage surprise signal onto a signed QG position for IBKR paper."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from natgas.calendar import current_target_week, report_release_datetime
from natgas.ingest.consensus import load_consensus
from natgas.predictions import load_json_log
from natgas.signal.paper import consecutive_losses, load_ledger
from natgas.signal.translate import MAX_CONSECUTIVE_LOSSES, MAX_CONTRACTS, TradeSignal, build_signal


def _aware(now: datetime) -> datetime:
    if now.tzinfo is None:
        return now.replace(tzinfo=UTC)
    return now


def entry_window(week_ending, now: datetime) -> tuple[datetime, datetime]:
    """Wednesday 00:00 ET of the print week → Thursday 10:30 ET print."""
    release = report_release_datetime(week_ending)
    start = datetime(
        release.year, release.month, release.day, 0, 0, tzinfo=release.tzinfo
    ) - timedelta(days=1)
    return start, release


def signed_qty(side: str, n_contracts: int) -> int:
    if n_contracts <= 0 or side == "flat":
        return 0
    n = min(int(n_contracts), MAX_CONTRACTS)
    if side == "long":
        return n
    if side == "short":
        return -n
    return 0


def _latest_pred_consensus(week) -> tuple[float | None, float | None]:
    preds = load_json_log()
    consensus = load_consensus()
    predicted = None
    if not preds.empty:
        match = preds[preds["target_week_ending"] == week]
        if not match.empty:
            predicted = float(match.sort_values("ts_utc").iloc[-1]["predicted_change_bcf"])
    street = None
    if not consensus.empty:
        match = consensus[consensus["week_ending"] == week]
        if not match.empty:
            street = float(match.iloc[-1]["consensus_median"])
    return predicted, street


def intended_position(now: datetime | None = None) -> dict[str, Any]:
    """Desired signed QG qty right now. After the print, this is always 0 until next Wednesday."""
    now = _aware(now or datetime.now(tz=UTC))
    week = current_target_week(now)
    start, release = entry_window(week, now)
    predicted, consensus = _latest_pred_consensus(week)
    standing_down = False
    try:
        standing_down = consecutive_losses(load_ledger()) >= MAX_CONSECUTIVE_LOSSES
    except (OSError, ValueError):
        standing_down = False

    signal: TradeSignal | None = None
    if predicted is not None and consensus is not None:
        signal = build_signal(predicted, consensus)

    reason_parts = []
    qty = 0
    if now < start:
        reason_parts.append(f"before Wednesday entry window for {week.isoformat()}")
    elif now >= release:
        reason_parts.append(f"EIA print window closed {release.isoformat()}")
    elif standing_down:
        reason_parts.append(f"stand-down after {MAX_CONSECUTIVE_LOSSES} consecutive losses")
    elif signal is None:
        reason_parts.append("need model prediction and consensus before sizing")
    else:
        qty = signed_qty(signal.side, signal.n_contracts)
        reason_parts.append(signal.size_reason)

    return {
        "week_ending": week.isoformat(),
        "entry_start": start.isoformat(),
        "release_at": release.isoformat(),
        "in_window": start <= now < release,
        "predicted": predicted,
        "consensus": consensus,
        "side": "flat" if qty == 0 else ("long" if qty > 0 else "short"),
        "n_contracts": abs(qty),
        "signed_qty": qty,
        "reason": "; ".join(reason_parts),
        "standing_down": standing_down,
    }
