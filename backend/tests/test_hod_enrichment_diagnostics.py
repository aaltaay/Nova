"""HOD Momo's background quote pass says how it went on ``/api/diagnostics`` (#891).

A failing pass left one log line and nothing on the checklist. Every pass now leaves a record
(``ibkr.background_quotes.status``) and the ``hod_enrichment`` row reads it: whole, partial,
deferred, failed, recovered, each with its age; what Nova does not know reads unknown.
"""
from __future__ import annotations

import asyncio

import pytest

from diagnostics import collect_enrichment, gather as gather_mod
from ibkr import background_quotes, discovery
from runtime_state import ScannerRuntimeState, get_runtime_state, set_runtime_state_for_testing

T0 = 1_000_000.0
STALE = 115.0
NAMES = ["AIXI", "SCNI", "FCHL"]


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    from ibkr import ticks
    import sim.mode

    background_quotes.reset_for_tests()
    live = {"AIXI": {"price": 3.2, "volume": 4_100_000, "prev_close": 2.4}}
    monkeypatch.setattr(ticks, "last_quotes", lambda syms: {s: live[s] for s in syms if s in live})
    monkeypatch.setattr(sim.mode, "is_replay_desk", lambda: False)
    previous = set_runtime_state_for_testing(ScannerRuntimeState())
    yield
    set_runtime_state_for_testing(previous)
    background_quotes.reset_for_tests()


def _pass(monkeypatch, *, at, answers=None, stopped=None, detail="", bridge_fails=False, names=NAMES):
    """One enrichment pass whose snapshot answered ``answers`` and stopped for ``stopped``."""
    async def fake_snapshot(syms, *, report=None, **_kw):
        report.update(asked=len(syms), answered=len(answers or {}), stopped=stopped, detail=detail)
        return dict(answers or {})

    monkeypatch.setattr(discovery, "snapshot_quotes", fake_snapshot)

    def run_ibkr(coro):
        result = asyncio.run(coro)
        return None if bridge_fails else result

    return background_quotes.gather(list(names), run_ibkr=run_ibkr, budget_sec=18.0, max_names=10, now=at)


def _row(now, **kw):
    rows = collect_enrichment.enrichment_rows(
        status=background_quotes.status(), now=now, stale_after_sec=STALE, **kw,
    )
    assert len(rows) == 1 and rows[0]["id"] == "hod_enrichment" and rows[0]["group"] == "market_data"
    return rows[0]


SCNI = {"SCNI": {"price": 2.02, "volume": 33_900_000, "prev_close": 1.16}}
BOTH = {**SCNI, "FCHL": {"price": 1.1, "volume": 900_000, "prev_close": 1.0}}


def test_before_any_pass_the_row_is_unknown_and_says_why():
    row = _row(T0)
    assert row["state"] == "unknown"
    assert "no pass has finished since this backend started" in row["detail"]
    assert row["evidence"]["last"] is None and row["evidence"]["last_ok_at"] is None


def test_a_whole_pass_is_ok_with_its_counts_and_age(monkeypatch):
    _pass(monkeypatch, at=T0, answers=BOTH)
    row = _row(T0 + 12)
    assert row["state"] == "ok"
    assert "1 of 3 names read from live lines, 2 of 2 snapshot names priced" in row["detail"]
    assert "12 s ago" in row["detail"]
    assert row["evidence"]["last"]["outcome"] == "ok" and row["evidence"]["last_ok_at"] == pytest.approx(T0, abs=1)


def test_a_pass_with_every_name_on_a_live_line_asks_ibkr_nothing_and_is_ok(monkeypatch):
    def never(_coro):
        raise AssertionError("no snapshot is asked when every name has a live line")

    background_quotes.gather(["AIXI"], run_ibkr=never, budget_sec=18.0, max_names=10, now=T0)
    assert _row(T0 + 1)["state"] == "ok"
    assert background_quotes.status()["last"]["asked"] == 0


def test_a_pass_cut_short_by_its_budget_is_partial_and_keeps_its_answers(monkeypatch):
    quotes = _pass(monkeypatch, at=T0, answers=SCNI, stopped="budget",
                   detail="IBKR had not answered every chunk when the budget ended")
    assert sorted(quotes) == ["AIXI", "SCNI"]
    row = _row(T0 + 5)
    assert row["state"] == "ok" and row["detail"].startswith("partial 5 s ago")
    assert "1 of 2 snapshot names priced" in row["detail"] and "budget ended" in row["detail"]


def test_a_pass_that_gave_way_to_a_chart_is_deferred_and_keeps_the_live_lines(monkeypatch):
    quotes = _pass(monkeypatch, at=T0, stopped="preempted", detail="an open chart's history request took priority")
    assert sorted(quotes) == ["AIXI"]
    row = _row(T0 + 5)
    assert row["state"] == "ok" and row["detail"].startswith("deferred 5 s ago")
    assert "last good pass: unknown" in row["detail"]           # it has not worked yet: said, not guessed
    assert background_quotes.status()["failures_in_a_row"] == 0


def test_a_lost_bridge_call_is_a_failed_pass_named_on_the_row(monkeypatch):
    quotes = _pass(monkeypatch, at=T0, answers=BOTH, bridge_fails=True)
    assert sorted(quotes) == ["AIXI"]                           # the live lines are still used
    _pass(monkeypatch, at=T0 + 30, answers=BOTH, bridge_fails=True)
    row = _row(T0 + 40, bridge_error="ibkr: TimeoutError: TimeoutError()", bridge_error_at=T0 + 30)
    assert row["state"] == "warn"
    assert "failed 10 s ago" in row["detail"] and "2 failed passes in a row" in row["detail"]
    assert "TimeoutError" in row["detail"] and "last good pass: unknown" in row["detail"]
    assert row["since"] == pytest.approx(T0, abs=1)             # failing since the first of the run
    assert "never permits or blocks an order" in row["cause"]


def test_a_budget_that_ended_with_no_answer_is_a_failure(monkeypatch):
    _pass(monkeypatch, at=T0, stopped="budget", detail="IBKR had not answered every chunk when the budget ended")
    assert _row(T0 + 1)["state"] == "warn"


def test_recovery_is_said_with_when_and_after_how_many(monkeypatch):
    _pass(monkeypatch, at=T0, answers=BOTH)
    _pass(monkeypatch, at=T0 + 30, bridge_fails=True)
    _pass(monkeypatch, at=T0 + 60, bridge_fails=True)
    assert "last good pass 70 s ago" in _row(T0 + 70)["detail"]
    _pass(monkeypatch, at=T0 + 90, answers=BOTH)
    row = _row(T0 + 100)
    assert row["state"] == "ok" and row["since"] is None
    assert "recovered 10 s ago after 2 failed passes" in row["detail"]
    status = background_quotes.status()
    assert status["failures_in_a_row"] == 0 and status["failing_since"] is None
    assert status["last_failure"]["at"] == pytest.approx(T0 + 60, abs=1)
    later = T0 + 90 + collect_enrichment.RECOVERY_SHOWN_SEC + 30
    _pass(monkeypatch, at=later, answers=BOTH)
    assert "recovered" not in _row(later + 1)["detail"]         # old news leaves the row; the evidence keeps it


def test_a_deferred_pass_after_a_failure_is_not_called_a_recovery(monkeypatch):
    _pass(monkeypatch, at=T0, bridge_fails=True)
    _pass(monkeypatch, at=T0 + 30, stopped="queue", detail="another IBKR request held the cold slot until the budget ended")
    status = background_quotes.status()
    assert status["failures_in_a_row"] == 1 and status["recovered_at"] is None


def test_a_disconnected_gateway_reads_off_not_a_warning(monkeypatch):
    _pass(monkeypatch, at=T0, stopped="not_connected", detail="IBKR is not connected")
    row = _row(T0 + 1)
    assert row["state"] == "off" and "IBKR is not connected" in row["detail"]


def test_an_empty_universe_reads_off_and_keeps_the_failure_history(monkeypatch):
    _pass(monkeypatch, at=T0, bridge_fails=True)
    background_quotes.note_idle("the HOD Momo universe is empty", now=T0 + 30)
    row = _row(T0 + 31)
    assert row["state"] == "off" and "nothing to enrich" in row["detail"]
    assert background_quotes.status()["failures_in_a_row"] == 1


def test_no_pass_for_a_long_time_is_unknown_not_a_stale_ok(monkeypatch):
    _pass(monkeypatch, at=T0, answers=BOTH)
    row = _row(T0 + STALE + 60)
    assert row["state"] == "unknown" and "no pass has finished since" in row["detail"]
    assert row["evidence"]["last"]["outcome"] == "ok"


def test_a_reconnect_during_the_bridged_call_drops_its_result_and_reads_failed(monkeypatch):
    """``run_coro`` refuses a result from a session that reconnected under it; the pass says so."""
    import ibkr_bridge
    from ibkr import client as ibkr_client
    from ibkr import session_state as session

    async def slow_snapshot(syms, *, report=None, **_kw):
        await asyncio.sleep(0.05)
        report.update(asked=len(syms), answered=2, stopped=None, detail="")
        return dict(BOTH)

    monkeypatch.setattr(discovery, "snapshot_quotes", slow_snapshot)

    async def _main():
        loop = asyncio.get_running_loop()
        monkeypatch.setattr(ibkr_client, "_loop", loop)
        fut = loop.run_in_executor(None, lambda: background_quotes.gather(
            list(NAMES), run_ibkr=ibkr_bridge.run_ibkr, budget_sec=18.0, max_names=10))
        await asyncio.sleep(0.01)
        session.set_connecting()
        session.set_synchronizing()
        session.set_ready()
        return await fut

    quotes = asyncio.run(_main())
    assert sorted(quotes) == ["AIXI"]                           # the old session's answers are not applied
    last = background_quotes.status()["last"]
    assert last["outcome"] == "failed" and last["stopped"] == "bridge"
    state = get_runtime_state()
    row = _row(last["at"] + 1, bridge_error=state.ibkr_bridge_last_error, bridge_error_at=state.ibkr_bridge_last_error_ts)
    assert row["state"] == "warn" and "StaleIbkrSessionError" in row["detail"]


def test_the_checklist_carries_the_row(monkeypatch):
    _pass(monkeypatch, at=T0, answers=BOTH)
    rows = {r["id"]: r for r in gather_mod.gather(now=T0 + 3)["rows"]}
    assert rows["hod_enrichment"]["state"] == "ok"
    assert rows["hod_enrichment"]["evidence"]["stale_after_sec"] == 115.0


def test_the_record_is_read_by_diagnostics_only():
    """Informational: no order, arming or view gate may read the pass record."""
    from pathlib import Path

    backend = Path(__file__).resolve().parents[1]
    readers = sorted(
        str(p.relative_to(backend)).replace("\\", "/")
        for p in backend.rglob("*.py")
        if "tests" not in p.parts and "background_quotes.status(" in p.read_text(encoding="utf-8", errors="ignore")
    )
    assert readers and all(path.startswith("diagnostics/") for path in readers), readers
