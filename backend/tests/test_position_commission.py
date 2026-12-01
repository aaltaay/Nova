"""Session commission join -- CommissionReport only, never avg_cost - fill.

#810: a fill whose commission is unknown makes its symbol's total unknown (None), never the sum of
the fills that did report. Isolated ledgers only; no broker.
"""
from __future__ import annotations

import pytest

from execution import ledger_generation, store, store_facts
from ibkr.position_commission import attach_session_commissions


def test_attach_uses_real_report_only(monkeypatch):
    monkeypatch.setattr(
        "execution.store_facts.session_commission_by_symbol",
        lambda **_k: {"SPCX": 1.0},
    )
    monkeypatch.setattr(
        "execution.closed_blotter.session_start_ts",
        lambda: 0.0,
    )
    out = attach_session_commissions([
        {"symbol": "SPCX", "qty": 1, "avg_cost": 151.48},
        {"symbol": "ZTG", "qty": 1, "avg_cost": 1.76},
    ])
    assert out[0]["commission"] == 1.0
    assert out[1]["commission"] is None


def test_empty_rows_stay_empty():
    assert attach_session_commissions([]) == []


# -- #810: an unknown fill makes the total unknown ---------------------------------


@pytest.fixture
def stable_identity(monkeypatch):
    """As on Windows: a write does not change the ledger file's identity, so only the
    generation can refresh the kept read."""
    monkeypatch.setattr(ledger_generation, "file_key", lambda path: (str(path), "born"))


def _place(
    key: str,
    *,
    symbol: str = "IVF",
    status: str | None = "filled",
    broker_status: str | None = None,
    filled_qty: float | None = 1.0,
    commission: float | None = 1.0,
) -> str:
    execution_id, is_new = store.reserve(
        idempotency_key=key, operation="place", source="manual",
        symbol=symbol, received_ns=1, payload={"qty": 1, "side": "BUY"},
    )
    assert is_new
    store.update_stages(execution_id, status=status, broker_status=broker_status)
    store_facts.record_broker_facts(execution_id, filled_qty=filled_qty, commission=commission)
    return execution_id


def _read() -> dict[str, float | None]:
    return store_facts.session_commission_by_symbol(since_ts=0.0)


def _position(symbol: str, monkeypatch) -> float | None:
    monkeypatch.setattr("execution.closed_blotter.session_start_ts", lambda: 0.0)
    return attach_session_commissions([{"symbol": symbol, "qty": 1}])[0]["commission"]


def test_one_unknown_fill_makes_the_position_commission_unknown(monkeypatch):
    _place("mixed-known", commission=1.25)
    _place("mixed-unknown", commission=None)
    assert _read() == {"IVF": None}
    assert _position("IVF", monkeypatch) is None


def test_a_cancelled_order_with_a_partial_fill_and_no_report_counts_as_unknown():
    _place("partial-known", commission=1.25)
    _place("partial-cancelled", status="acked", broker_status="Cancelled",
           filled_qty=1.0, commission=None)
    assert _read() == {"IVF": None}


def test_an_unfilled_cancelled_or_rejected_row_does_not_make_it_unknown():
    _place("unfilled-known", commission=1.25)
    _place("unfilled-cancelled", status="acked", broker_status="Cancelled",
           filled_qty=None, commission=None)
    _place("unfilled-inactive", status="acked", broker_status="Inactive",
           filled_qty=0.0, commission=None)
    assert _read() == {"IVF": 1.25}


def test_all_unknown_stays_unknown_and_a_reported_zero_stays_zero(monkeypatch):
    _place("all-unknown-1", symbol="ZTG", commission=None)
    _place("all-unknown-2", symbol="ZTG", commission=None)
    _place("zero-1", symbol="SPCX", commission=0.0)
    assert _read() == {"ZTG": None, "SPCX": 0.0}
    assert _position("SPCX", monkeypatch) == 0.0
    assert _position("ZTG", monkeypatch) is None


def test_all_known_sums_and_one_symbols_unknown_leaves_the_others_whole():
    _place("sum-1", commission=1.25)
    _place("sum-2", commission=0.75)
    _place("other-known", symbol="ZTG", commission=0.5)
    _place("other-unknown", symbol="ZTG", commission=None)
    assert _read() == {"IVF": 2.0, "ZTG": None}


def test_a_late_report_completes_the_total_and_a_lost_one_makes_it_unknown_again(stable_identity):
    _place("late-known", commission=1.25)
    late = _place("late-unknown", commission=None)
    assert _read() == {"IVF": None}
    store_facts.record_broker_facts(late, commission=0.75)
    assert _read() == {"IVF": 2.0}
    store_facts.record_broker_facts(late, commission_unknown=True)
    assert _read() == {"IVF": None}


def test_the_session_total_is_unknown_without_a_read_failure(monkeypatch):
    """The day P&L meter's reader: a missing report is unknown, and is not a ledger read failure."""
    from bot import day_pnl

    day_pnl.reset_for_tests()
    monkeypatch.setattr("execution.closed_blotter.session_start_ts", lambda: 0.0)
    _place("total-known", commission=1.25)
    _place("total-unknown", symbol="ZTG", commission=None)
    assert day_pnl._read_commissions() == (None, None)
    assert day_pnl.session_commission_total() is None
    assert day_pnl.commission_hold("live") is None
    assert day_pnl.commission_reports_missing() == ["ZTG"]
