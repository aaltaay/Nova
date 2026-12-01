"""HOD Momo consolidation, broadcast, and WebSocket client boundary.

Every ``/ws/hod-momo`` frame but the keep-alive ping is sent from here, and the
live list changes only while ``HodMomoState.feed_lock`` is held (#800):
``emit_due_alerts`` adds and sends the due alerts, ``restate_feed`` replaces the
list (the 04:00 rollover, the explicit Clear) and restates it to every desk, and
``add_desk`` sends a new desk the whole list before any alert frame can reach it.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any, Callable, TypeVar

import hod_momo_persist as _persist
import hod_momo_state as _state
from alerts.hooks import notify_hod_alert_async
from constants import (
    HOD_MOMO_DESK_HUNG_CLOSE_CODE,
    HOD_MOMO_DESK_SEND_TIMEOUT_SEC,
    HOD_MOMO_FLUSH_TICK_SEC,
)
from hod_momo_alert_queue import take_due
from hod_momo_models import AlertObject, alert_to_dict

logger = logging.getLogger(__name__)

_Answer = TypeVar("_Answer")


async def flush_consolidated_loop() -> None:
    """Emit expired same-symbol consolidation buckets."""
    while True:
        try:
            await asyncio.sleep(HOD_MOMO_FLUSH_TICK_SEC)
            await emit_due_alerts()
            # Throttled, not forced: a forced save each tick wrote the whole
            # day's file every second while alerts flowed (#553).
            _persist.flush_pending_alert_save(force=False)
            _persist.flush_pending_highs_save(force=False)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("HOD Momo flush loop error: %s", exc)


async def emit_due_alerts() -> list[AlertObject]:
    """Add the queued alerts now due to today's list and send each one to every desk.

    The whole tick holds the feed lock: a rollover or Clear lands before the tick
    or after it, never between its alerts, so none of them joins a list that was
    just replaced or reaches a desk behind the list that replaced it.
    """
    state = _state.get_state()
    async with state.feed_lock:
        # momentum consolidates bursts of the *same* strategy: one row per
        # strategy_id, so Former Momo is never folded into Low Float's row.
        due: list[AlertObject] = take_due(state, time.time())
        for alert in due:
            state.today_alerts.insert(0, alert)
            _persist.save_alerts()
            await _send_to_desks(json.dumps({"type": "alert", "alert": alert_to_dict(alert)}))
            asyncio.create_task(notify_hod_alert_async(alert_to_dict(alert)))
    return due


async def restate_feed(change: Callable[[], _Answer]) -> _Answer:
    """Run ``change`` on today's list; when it answers truthy, restate the list to every desk.

    The one way an open desk's list is replaced: the 04:00 rollover (``change``
    answers whether the session rolled) and ``DELETE /api/hod-momo/alerts``. An
    ``alert`` frame only adds to a desk's list, so a reset that is not restated
    leaves the old day on screen (04:00 rollover, 2026-10-19). Both steps hold the
    feed lock: each desk gets the ``initial`` frame after every alert added before
    the change and before every alert added after it.
    """
    async with _state.get_state().feed_lock:
        answer = change()
        if answer:
            await _send_to_desks(json.dumps(get_ws_initial_payload()))
    return answer


async def add_desk(ws: Any) -> bool:
    """Join ``ws`` to the feed and send it today's whole list, under the feed lock.

    No alert frame can reach the desk ahead of the list it adds to. Answers
    False when the desk did not take its list: it is out of the feed (and, if it
    hung, its socket is being closed), so the caller stops serving it.
    """
    state = _state.get_state()
    async with state.feed_lock:
        state.hod_ws_clients.add(ws)
        joined = await _send_to_desk(ws, json.dumps(get_ws_initial_payload()))
        if not joined:
            state.hod_ws_clients.discard(ws)
    return joined


async def _send_to_desks(text: str) -> None:
    """Send one frame to every open desk, all at once, each within the send limit.

    A desk whose send fails or hangs is dropped; the rest already have the frame
    and wait on nobody (#1264). Each desk still gets its frames in order: the
    callers hold the feed lock, and this returns only when every send has ended.
    """
    state = _state.get_state()
    desks = list(state.hod_ws_clients)
    if not desks:
        return
    sent = await asyncio.gather(*(_send_to_desk(ws, text) for ws in desks))
    for ws, ok in zip(desks, sent, strict=True):
        if not ok:
            state.hod_ws_clients.discard(ws)


async def _send_to_desk(ws: Any, text: str) -> bool:
    """Send one frame to one desk within ``HOD_MOMO_DESK_SEND_TIMEOUT_SEC``; False when it did not go.

    A desk that stops reading without closing its socket (a frozen window) never
    errors, it just never returns. Dropping it from the feed alone would leave it
    connected and deaf, so its socket is closed: the desk reconnects and gets
    today's whole list (#1264).
    """
    try:
        await asyncio.wait_for(ws.send_text(text), timeout=HOD_MOMO_DESK_SEND_TIMEOUT_SEC)
        return True
    except asyncio.TimeoutError:
        logger.warning(
            "HOD Momo: a desk did not take a frame in %.1f s; dropping it and closing its socket so it reconnects",
            HOD_MOMO_DESK_SEND_TIMEOUT_SEC,
        )
        _close_hung_desk(ws)
        return False
    except Exception:
        logger.debug("HOD Momo: a desk's send failed; dropping it", exc_info=True)
        return False


# Closes of hung desks still running. The close is not awaited under the feed
# lock (a socket that would not take a frame may not take its close either), and
# the set keeps each task alive until it ends.
_closing_desks: set[asyncio.Task] = set()


def _close_hung_desk(ws: Any) -> None:
    task = asyncio.create_task(_close_desk(ws))
    _closing_desks.add(task)
    task.add_done_callback(_closing_desks.discard)


async def _close_desk(ws: Any) -> None:
    try:
        await asyncio.wait_for(
            ws.close(code=HOD_MOMO_DESK_HUNG_CLOSE_CODE), timeout=HOD_MOMO_DESK_SEND_TIMEOUT_SEC,
        )
    except asyncio.TimeoutError:
        logger.warning(
            "HOD Momo: a hung desk's socket did not close in %.1f s; it stays out of the feed until it reconnects",
            HOD_MOMO_DESK_SEND_TIMEOUT_SEC,
        )
    except Exception:
        logger.warning("HOD Momo: closing a hung desk's socket failed", exc_info=True)


def add_ws_client(ws: Any) -> None:
    _state.get_state().hod_ws_clients.add(ws)


def remove_ws_client(ws: Any) -> None:
    _state.get_state().hod_ws_clients.discard(ws)


def get_ws_clients() -> set:
    return _state.get_state().hod_ws_clients


def get_today_alerts() -> list[dict]:
    return [alert_to_dict(alert) for alert in _state.get_state().today_alerts]


def clear_today_alerts() -> dict:
    state = _state.get_state()
    cleared = len(state.today_alerts)
    state.today_alerts = []
    state.pending_consolidation = {}
    state.consolidation_bursts = {}
    _persist.save_alerts(force=True)
    logger.info(
        "HOD Momo: cleared %d alerts for today (user request)",
        cleared,
    )
    from hod_momo_session import current_date_et

    return {
        "cleared": cleared,
        "date": current_date_et(),
        "alerts": [],
        "total": 0,
    }


def get_ws_initial_payload() -> dict:
    alerts = get_today_alerts()
    return {
        "type": "initial",
        "alerts": alerts,
        "total": len(alerts),
    }
