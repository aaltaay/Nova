"""Quotes for a background pass over many names: the live Level 1 lines first, then a budgeted
cold snapshot of the rest, in turns (#891).

HOD Momo's enrichment snapshotted its whole active set (up to 40 names) every 30 s. Off hours IBKR
takes up to ~11 s per 5-name snapshot, so the call ran past the 25 s thread bridge on every pass
since at least 2026-10-10, the bridge cancelled it, and nothing it asked for was ever used. Most of
those names already have a live Level 1 line holding the same price, volume and prior close.

So: a name with a live line is read from it (memory, no request); the rest go to
``ibkr.discovery.snapshot_quotes`` with a budget, at most ``max_names`` a pass, the longest since
their last try first. A name is marked tried whether or not IBKR answered, so one that never
answers moves to the back instead of holding the front every pass.

Every pass leaves a record (``status()``) for the ``hod_enrichment`` row on ``/api/diagnostics``:
whole, partial, deferred or failed, with when, and when it last worked. The record is a fact for
the checklist only; nothing reads it to permit or refuse an order.
"""
from __future__ import annotations

import logging
import time
from typing import Any, Callable

logger = logging.getLogger(__name__)

OUTCOME_OK = "ok"                # every name asked this pass was asked of IBKR
OUTCOME_PARTIAL = "partial"      # the snapshot stopped early with some answers
OUTCOME_DEFERRED = "deferred"    # the snapshot gave way (a chart, a busy slot) with none; asked again
OUTCOME_FAILED = "failed"        # the snapshot answered nothing, or the bridged call was lost
OUTCOME_IDLE = "idle"            # nothing to enrich
# ``stopped`` when the bridged call itself returned nothing (``run_ibkr`` gave ``None``).
STOPPED_BRIDGE = "bridge"
_BRIDGE_WORDS = "the bridged IBKR call failed, timed out or was dropped for a reconnect"
# ``snapshot_quotes`` stop reasons that are giving way, never a fault.
_GAVE_WAY = frozenset({"preempted", "queue"})
_KEEPS_ANSWERS = _GAVE_WAY | {"budget", "slot_stuck"}

# When each name was last sent for a snapshot (process memory, pruned to the names asked about).
_tried_at: dict[str, float] = {}


def _blank() -> dict[str, Any]:
    return {"passes": 0, "last": None, "last_ok_at": None, "last_failure": None,
            "failing_since": None, "failures_in_a_row": 0, "recovered_at": None, "recovered_after": 0}


_status: dict[str, Any] = _blank()


def reset_for_tests() -> None:
    _tried_at.clear()
    _status.clear()
    _status.update(_blank())


def status() -> dict[str, Any]:
    """The last pass and what is known of the ones before it; ``None`` where nothing happened yet."""
    out = dict(_status)
    for key in ("last", "last_failure"):
        out[key] = dict(out[key]) if out[key] else None
    return out


def note_idle(reason: str, *, now: float | None = None) -> None:
    """The loop ran and had nothing to enrich. Failure history is left as it was."""
    _status["last"] = {"at": time.time() if now is None else float(now), "outcome": OUTCOME_IDLE,
                       "stopped": None, "detail": reason}


def _outcome(answered: int, stopped: str | None) -> str:
    if stopped is None:
        return OUTCOME_OK
    if answered and stopped in _KEEPS_ANSWERS:
        return OUTCOME_PARTIAL
    return OUTCOME_DEFERRED if stopped in _GAVE_WAY else OUTCOME_FAILED


def _record(*, at: float, stopped: str | None, detail: str, answered: int, **facts: Any) -> None:
    outcome = _outcome(answered, stopped)
    _status["passes"] += 1
    _status["last"] = {"at": at, "outcome": outcome, "stopped": stopped, "detail": detail,
                       "answered": answered, **facts}
    if outcome == OUTCOME_FAILED:
        if not _status["failures_in_a_row"]:
            _status["failing_since"] = at
        _status["failures_in_a_row"] += 1
        _status["last_failure"] = {"at": at, "stopped": stopped, "detail": detail}
        logger.warning("Background quotes: pass failed (%s) -- %d in a row", detail or stopped,
                       _status["failures_in_a_row"])
    elif outcome in (OUTCOME_OK, OUTCOME_PARTIAL):
        if _status["failures_in_a_row"]:
            logger.info("Background quotes: recovered after %d failed pass(es)", _status["failures_in_a_row"])
            _status.update(recovered_at=at, recovered_after=_status["failures_in_a_row"])
        _status.update(failures_in_a_row=0, failing_since=None, last_ok_at=at)


def streamed(symbols: list[str]) -> dict[str, dict[str, Any]]:
    """The names whose live Level 1 line holds a price: ``{symbol: {price, volume, prev_close, quote_quality}}``.

    A replay desk's quotes are the recording's, never a live pass's, so it reads none.
    """
    from ibkr import ticks
    from sim.mode import is_replay_desk

    if is_replay_desk():
        return {}
    return {sym: row for sym, row in ticks.last_quotes(symbols).items() if row.get("price") is not None}


def snapshot_turn(symbols: list[str], *, now: float, max_names: int) -> list[str]:
    """This pass's names to snapshot: at most ``max_names``, the longest since their last try first."""
    turn = sorted(symbols, key=lambda s: _tried_at.get(s, 0.0))[:max(0, int(max_names))]
    wanted = set(symbols)
    for sym in [s for s in _tried_at if s not in wanted]:
        del _tried_at[sym]
    for sym in turn:
        _tried_at[sym] = now
    return turn


def gather(
    symbols: list[str],
    *,
    run_ibkr: Callable[[Any], Any],
    budget_sec: float,
    max_names: int,
    now: float | None = None,
) -> dict[str, dict[str, Any]]:
    """Live-line quotes for ``symbols``, plus this pass's budgeted snapshot. Blocking: run it off the loop."""
    from ibkr import discovery

    quotes = streamed(symbols)
    rest = [s for s in symbols if s not in quotes]
    started, clock = time.time() if now is None else float(now), time.monotonic()
    turn = snapshot_turn(rest, now=started, max_names=max_names)
    facts = {"symbols": len(symbols), "live": len(quotes), "asked": len(turn), "waiting": len(rest) - len(turn)}

    def _done(stopped: str | None, detail: str, answered: int) -> None:
        took = time.monotonic() - clock
        _record(at=started + took, stopped=stopped, detail=detail, answered=answered,
                elapsed_sec=round(took, 3), **facts)

    if not turn:
        _done(None, "", 0)
        return quotes
    report: dict[str, Any] = {}
    try:
        snapped = run_ibkr(discovery.snapshot_quotes(turn, budget_sec=budget_sec, report=report))
    except Exception as exc:
        _done("error", f"{type(exc).__name__}: {exc}", 0)
        raise
    if snapped is None:
        # The bridge cancelled or refused the call: whatever the coroutine wrote is not a result.
        _done(STOPPED_BRIDGE, _BRIDGE_WORDS, 0)
        return quotes
    _done(report.get("stopped"), str(report.get("detail") or ""), len(snapped))
    quotes.update({sym: q for sym, q in snapped.items() if sym not in quotes})
    return quotes
