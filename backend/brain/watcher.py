"""Nova's own watch over the brain, every ``BRAIN_TICK_SEC`` (ADR 072 decisions 1, 7). Registered as ``brain`` in
``app_runtime_tasks``.

- **Flat by.** At the brain's flat-by time (``trader-limits.json``, 15:55 ET) Nova cancels the brain's working
  orders and closes its shares on Paper, whatever its switch says. A stock handed to the operator is the operator's:
  its shares stay and its stop and target keep resting.
- **A program that stopped answering** is said once on the brain's stream. Nothing is sold for it: its stop and
  target keep resting.
- **Fills** are said on the stream as the brain's position changes.
- **The morning wake.** On a trading day Nova turns the brain's switch On once, unless you set it that day
  (``traders.wake``, ADR 072 Amendment 2).

A failed pass is logged and the next one runs; nothing here opens a position.
"""
from __future__ import annotations

import asyncio
import logging

from brain import book, orders, session
from brain.constants_brain import BRAIN_ORIGIN, BRAIN_TICK_SEC

logger = logging.getLogger(__name__)
_FLAT_RETRY_SEC = 60.0
_EPS = 1e-9
_last_flat_try = 0.0
_seen: dict[str, float] | None = None


def _past_flat_by() -> str | None:
    from market import now_et
    from traders import limits

    clock, flat_by = now_et(), str(limits.of(BRAIN_ORIGIN)["flat_by"])
    return flat_by if clock.weekday() < 5 and clock.strftime("%H:%M") >= flat_by else None


async def _flat_by(now: float) -> None:
    global _last_flat_try
    flat_by = _past_flat_by()
    if flat_by is None or now - _last_flat_try < _FLAT_RETRY_SEC:
        return
    try:
        if not book.positions() and not book.working(with_handed=False):
            return
    except book.ReadError:
        logger.warning("BRAIN flat by: Paper could not be read; trying again", exc_info=True)
        return
    _last_flat_try = now
    problems = await orders.close()
    if problems:
        session.event("flat_by", f"Flat by {flat_by} ET: Nova could not close everything -- {'; '.join(problems)}")
    else:
        session.event("flat_by", f"Flat by {flat_by} ET: Nova cancelled the brain's orders and closed its trade")


def _change(sym: str, was: float, now_qty: float, cost: float | None) -> tuple[str, str]:
    """``(kind, words)`` for the brain's shares in ``sym`` going from ``was`` to ``now_qty`` (below 0 is a short):
    ``fill`` when the position grew, ``close`` when it shrank."""
    grew = abs(now_qty) > abs(was)
    if now_qty > was:
        verb = "Bought back" if was < -_EPS else "Bought"
    else:
        verb = "Sold" if was > _EPS else "Sold short"
    left = "flat" if abs(now_qty) <= _EPS else f"{'holds' if now_qty > 0 else 'short'} {abs(now_qty):g}"
    at = f" at {cost:.4g}" if grew and cost is not None else ""
    return ("fill" if grew else "close"), f"{verb} {abs(now_qty - was):g} {sym}; {left}{at}"


def _fills() -> None:
    """Say each change in the brain's position on its stream."""
    global _seen
    try:
        lots = book.positions(with_handed=True)
    except book.ReadError:
        return
    before, _seen = _seen, {sym: lot["qty"] for sym, lot in lots.items()}
    if before is None:
        return
    for sym in sorted(set(before) | set(lots)):
        was, now_qty = before.get(sym, 0.0), _seen.get(sym, 0.0)
        if abs(now_qty - was) > _EPS:
            kind, words = _change(sym, was, now_qty, lots[sym]["avg_cost"] if sym in lots else None)
            session.event(kind, words, sym)


def _wake() -> None:
    from traders import wake

    try:
        wake.run_pass()
    except Exception:
        logger.exception("BRAIN watcher: the morning wake failed; trying again next pass")


async def run_pass(now: float | None = None) -> None:
    t = asyncio.get_running_loop().time() if now is None else float(now)
    _wake()
    if session.went_silent():
        session.event("silent", "The brain's program stopped answering. Nothing is sold for it: its stop and target "
                                "keep resting, and flat by still closes it.")
    _fills()
    await _flat_by(t)


async def run() -> None:
    while True:
        try:
            await run_pass()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("BRAIN watcher: a pass failed")
        await asyncio.sleep(BRAIN_TICK_SEC)


def reset_for_tests() -> None:
    global _last_flat_try, _seen
    _last_flat_try, _seen = 0.0, None
