"""A budgeted snapshot's one deadline covers the wait for the cold slot too (#891).

``snapshot_quotes(budget_sec=...)`` checked its budget before asking for the shared cold slot, but
the slot's own wait is 20 s and nothing looked at the clock once it was granted, and a chunk's wait
was floored at half a second. So a chunk could be sent after the budget had ended, and a slow chunk
followed by a queued one could still run HOD Momo's enrichment past the 25 s thread bridge, which
cancels the call and loses what had answered.

Fake IB, the real scheduler.
"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager

import pytest

import ibkr.discovery as discovery
import ibkr.snapshot_quotes as snapshot_mod
from ibkr import background_quotes, ib_scheduler
from ibkr.ib_scheduler import ColdDeadlinePassed, ColdSlotTimeout, cold_slot

SYMBOLS = ["A1", "A2", "A3", "A4", "A5", "B1", "B2"]   # two chunks of IBKR_COLD_SNAPSHOT_BATCH (5)
FIRST = SYMBOLS[:5]
BUDGET = 0.6
# The call must be back by its budget; the slack is the event loop's own (Windows timers are ~16 ms).
BACK_BY = BUDGET + 0.2


class _Contract:
    def __init__(self, symbol, *_a):
        self.symbol = symbol
        self.primaryExchange = "NASDAQ"


class _Ticker:
    def __init__(self, symbol):
        self.contract = _Contract(symbol)
        self.last, self.close, self.open, self.volume = 2.0, 1.0, float("nan"), 1000.0


class _IB:
    """Records each chunk it is sent; ``on_chunk(n)`` runs inside the nth request."""

    def __init__(self, on_chunk=None):
        self.sent: list[list[str]] = []
        self.on_chunk = on_chunk
        self.tasks: list[asyncio.Task] = []

    async def qualifyContractsAsync(self, *contracts):
        return list(contracts)

    async def reqTickersAsync(self, *contracts):
        self.sent.append([c.symbol for c in contracts])
        if self.on_chunk is not None:
            await self.on_chunk(len(self.sent))
        return [_Ticker(c.symbol) for c in contracts]


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    ib_scheduler.reset_for_testing()
    discovery._qualified_contracts.clear()
    background_quotes.reset_for_tests()
    monkeypatch.setattr(discovery, "_load_ib_types", lambda: True)
    monkeypatch.setattr(discovery, "_Stock", _Contract)
    yield
    ib_scheduler.reset_for_testing()
    discovery._qualified_contracts.clear()
    background_quotes.reset_for_tests()


def _snapshot(monkeypatch, ib, *, before=None, **kwargs):
    """Run one ``snapshot_quotes`` on a fresh loop: ``(quotes, seconds it took, its report)``."""
    monkeypatch.setattr(discovery._client, "get_ib", lambda: ib)
    report: dict = {}

    async def _run():
        loop = asyncio.get_running_loop()
        if before is not None:
            await before()
        started = loop.time()
        try:
            quotes = await discovery.snapshot_quotes(SYMBOLS, report=report, **kwargs)
        finally:
            took = loop.time() - started
            for task in ib.tasks:
                await task
        return quotes, took

    quotes, took = asyncio.run(_run())
    return quotes, took, report


async def _hold_slot(sec: float, *, interactive: bool = False) -> None:
    async with cold_slot(label="another_cold_job", interactive=interactive, droppable=False):
        await asyncio.sleep(sec)


def _holder_before(ib, sec: float):
    """Another cold job owns the slot before the snapshot asks for it."""
    async def _before():
        ib.tasks.append(asyncio.create_task(_hold_slot(sec)))
        await asyncio.sleep(0.02)
    return _before


def _queue_behind_first_chunk(ib, sec: float, *, interactive: bool = False):
    """Another job queues for the slot while the first chunk holds it, so it is served before the second."""
    async def _on_chunk(n):
        if n == 1:
            ib.tasks.append(asyncio.create_task(_hold_slot(sec, interactive=interactive)))
            await asyncio.sleep(0.02)
    return _on_chunk


class TestQueueWaitIsInsideTheBudget:
    def test_a_slot_busy_between_chunks_sends_nothing_after_the_budget(self, monkeypatch):
        ib = _IB()
        ib.on_chunk = _queue_behind_first_chunk(ib, 0.9)
        quotes, took, report = _snapshot(monkeypatch, ib, timeout_sec=15.0, budget_sec=BUDGET)
        assert ib.sent == [FIRST]                      # the second chunk was never sent
        assert sorted(quotes) == FIRST                 # what answered is kept
        assert took < BACK_BY
        assert report["stopped"] == "queue" and report["answered"] == 5

    def test_a_slot_busy_before_the_first_chunk_sends_nothing_and_returns_at_the_budget(self, monkeypatch):
        ib = _IB()
        quotes, took, report = _snapshot(
            monkeypatch, ib, before=_holder_before(ib, 0.9), timeout_sec=15.0, budget_sec=BUDGET,
        )
        assert ib.sent == [] and quotes == {}
        assert took < BACK_BY
        assert report["stopped"] == "queue" and report["answered"] == 0

    def test_a_slot_granted_after_the_budget_sends_nothing(self, monkeypatch):
        """Whatever the scheduler does, the clock is read again once the slot is held."""
        @asynccontextmanager
        async def _late_slot(**_kw):
            await asyncio.sleep(BUDGET + 0.1)
            yield

        monkeypatch.setattr(ib_scheduler, "cold_slot", _late_slot)
        ib = _IB()
        quotes, _took, report = _snapshot(monkeypatch, ib, timeout_sec=15.0, budget_sec=BUDGET)
        assert ib.sent == [] and quotes == {}
        assert report["stopped"] == "queue"

    def test_a_stranded_slot_keeps_what_a_budgeted_call_already_has(self, monkeypatch):
        import constants_ibkr as cibkr

        monkeypatch.setattr(cibkr, "IBKR_COLD_SLOT_ACQUIRE_TIMEOUT_SEC", 0.05)
        ib = _IB()
        ib.on_chunk = _queue_behind_first_chunk(ib, 0.4)
        quotes, _took, report = _snapshot(monkeypatch, ib, timeout_sec=15.0, budget_sec=5.0)
        assert ib.sent == [FIRST] and sorted(quotes) == FIRST
        assert report["stopped"] == "slot_stuck"


class TestChunkWaitIsInsideTheBudget:
    def test_a_chunk_that_starts_late_waits_only_what_is_left_and_is_cleaned_up(self, monkeypatch):
        """The wait was floored at half a second: 0.4 s into a 0.6 s budget the second chunk got 0.5 s."""
        async def _on_chunk(n):
            await asyncio.sleep(0.4 if n == 1 else 5.0)

        cancelled: list[list[str]] = []
        monkeypatch.setattr(snapshot_mod, "_cancel_snapshot_tickers",
                            lambda _ib, chunk: cancelled.append([c.symbol for c in chunk]))
        ib = _IB(_on_chunk)
        quotes, took, report = _snapshot(monkeypatch, ib, timeout_sec=15.0, budget_sec=BUDGET)
        assert sorted(quotes) == FIRST
        assert took < BACK_BY
        assert report["stopped"] == "budget"
        assert cancelled == [FIRST, SYMBOLS[5:]]       # the chunk that ran out is cancelled at IBKR too

    def test_an_interactive_chart_between_chunks_keeps_the_first_chunk(self, monkeypatch):
        ib = _IB()
        ib.on_chunk = _queue_behind_first_chunk(ib, 0.1, interactive=True)
        quotes, _took, report = _snapshot(monkeypatch, ib, timeout_sec=15.0, budget_sec=5.0)
        assert ib.sent == [FIRST] and sorted(quotes) == FIRST
        assert report["stopped"] == "preempted"

    def test_a_whole_answer_reports_nothing_stopped_it(self, monkeypatch):
        ib = _IB()
        quotes, _took, report = _snapshot(monkeypatch, ib, timeout_sec=15.0, budget_sec=5.0)
        assert sorted(quotes) == sorted(SYMBOLS)
        assert report == {"asked": 7, "answered": 7, "stopped": None, "detail": ""}


class TestCallersWithoutABudgetAreUnchanged:
    def test_they_wait_for_a_busy_slot_as_long_as_the_scheduler_allows(self, monkeypatch):
        ib = _IB()
        quotes, took, report = _snapshot(monkeypatch, ib, before=_holder_before(ib, 0.3), timeout_sec=0.5)
        assert sorted(quotes) == sorted(SYMBOLS) and took >= 0.25
        assert report["stopped"] is None

    def test_a_stranded_slot_still_answers_nothing(self, monkeypatch):
        import constants_ibkr as cibkr

        monkeypatch.setattr(cibkr, "IBKR_COLD_SLOT_ACQUIRE_TIMEOUT_SEC", 0.05)
        ib = _IB()
        quotes, _took, report = _snapshot(monkeypatch, ib, before=_holder_before(ib, 0.3), timeout_sec=0.5)
        assert quotes == {} and ib.sent == []
        assert report["stopped"] == "error"

    def test_a_stranded_slot_still_raises_for_a_caller_that_requires_success(self, monkeypatch):
        import constants_ibkr as cibkr

        monkeypatch.setattr(cibkr, "IBKR_COLD_SLOT_ACQUIRE_TIMEOUT_SEC", 0.05)
        ib = _IB()
        with pytest.raises(discovery.IbkrDiscoveryError, match="snapshot failed"):
            _snapshot(monkeypatch, ib, before=_holder_before(ib, 0.3), timeout_sec=0.5, require_success=True)


class TestColdSlotDeadline:
    def test_the_callers_deadline_ends_the_wait_and_leaves_the_slot_usable(self):
        async def _run():
            loop = asyncio.get_running_loop()
            holder = asyncio.create_task(_hold_slot(0.3))
            await asyncio.sleep(0.02)
            started = loop.time()
            with pytest.raises(ColdDeadlinePassed):
                async with cold_slot(label="snapshot_quotes", deadline=loop.time() + 0.1):
                    raise AssertionError("the slot was never free")
            assert loop.time() - started < 0.25
            await holder
            async with cold_slot(label="snapshot_quotes", deadline=loop.time() + 1.0):
                assert ib_scheduler.inflight_label() == "snapshot_quotes"

        asyncio.run(_run())

    def test_a_deadline_already_passed_never_takes_the_slot(self):
        async def _run():
            loop = asyncio.get_running_loop()
            with pytest.raises(ColdDeadlinePassed):
                async with cold_slot(label="snapshot_quotes", deadline=loop.time() - 0.01):
                    raise AssertionError("no work starts after the deadline")
            assert ib_scheduler.inflight_label() == ""

        asyncio.run(_run())

    def test_a_deadline_later_than_the_schedulers_own_wait_is_still_a_stranded_slot(self, monkeypatch):
        import constants_ibkr as cibkr

        monkeypatch.setattr(cibkr, "IBKR_COLD_SLOT_ACQUIRE_TIMEOUT_SEC", 0.05)

        async def _run():
            loop = asyncio.get_running_loop()
            holder = asyncio.create_task(_hold_slot(0.2))
            await asyncio.sleep(0.02)
            with pytest.raises(ColdSlotTimeout):
                async with cold_slot(label="snapshot_quotes", deadline=loop.time() + 5.0):
                    pass
            await holder

        asyncio.run(_run())
