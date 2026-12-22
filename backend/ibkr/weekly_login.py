"""IBKR's weekly phone login, asked for on Sunday evening instead of in the night (#14).

IBKR ends every saved login at the start of its week, Sunday 01:00 New York time. The Gateway that is
running keeps working until its own 11:45 PM restart that night, finds its saved login refused, and asks for
the phone while the operator sleeps. The 02:40 start asks once more and the prompt goes stale: on 2026-12-21
it opened at 02:40 and was approved at 10:58, so the desk had no prices for the whole premarket.

With ``NOVA_WEEKLY_LOGIN_AT=19:00`` Nova asks on Sunday at that time instead: the same fresh login the desk's
"Start fresh login" starts, and one notification to the operator's phone. A login made after the reset is
this week's, and the 11:45 PM restart keeps it.

- Off unless the operator sets the time. Nova never approves a login: IBKR Mobile does, on the phone.
- ``WEEKLY_LOGIN_TRIES`` a Sunday at most, ``WEEKLY_LOGIN_RETRY_SEC`` apart, each written to disk before it
  starts, so a backend restart cannot ask again. IBKR limited the account's logins twice on 2026-08-20 after a
  retry loop. A count that cannot be read, or written, asks nothing.
- Not when this week's login is already made: a Gateway whose API port is open and that was started after the
  reset had to be approved by phone, whoever started it. The port opens only once a login is through, so Nova's
  own connection dropping for a moment is not read as "logged out".

Owner: this module, the only reader and writer of ``weekly-login.json`` under the operator cache:
``{schema_version: 1, sunday: "YYYY-MM-DD", tries: [epoch seconds]}``.
Invalidation: another Sunday starts a new count. An unknown ``schema_version`` or an unreadable file is
"count_unreadable" until the file is removed: never an extra prompt.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from constants_ibkr import IBKR_HOST
from constants_relogin import (
    WEEKLY_LOGIN_AT_ENV,
    WEEKLY_LOGIN_EARLIEST_MIN,
    WEEKLY_LOGIN_END_MIN,
    WEEKLY_LOGIN_FILE,
    WEEKLY_LOGIN_LATEST_MIN,
    WEEKLY_LOGIN_RESET_HOUR,
    WEEKLY_LOGIN_RETRY_SEC,
    WEEKLY_LOGIN_TICK_SEC,
    WEEKLY_LOGIN_TRIES,
)
from paths import cache_dir

logger = logging.getLogger(__name__)

SCHEMA_VERSION = 1
ASK = "ask"
_ET = ZoneInfo("America/New_York")
_SUNDAY = 6
_last_reason: str | None = None


@dataclass(frozen=True)
class Serving:
    """The Gateway behind the desk's prices: is one logged in now (its API port is open), and when did it start
    (epoch seconds; ``None`` when Windows will not say)."""

    ready: bool
    since: float | None = None


def read_time(raw: str) -> tuple[int | None, str | None]:
    """``NOVA_WEEKLY_LOGIN_AT`` as (minutes past midnight New York time, what is wrong with it). Pure. Not set is
    ``(None, None)``: off. A value that is not a time Nova can ask at is off too, and says so."""
    text = raw.strip()
    if not text:
        return None, None
    hour, colon, minute = text.partition(":")
    if colon and hour.isdigit() and minute.isdigit() and len(minute) == 2 and int(minute) < 60:
        at = int(hour) * 60 + int(minute)
        if WEEKLY_LOGIN_EARLIEST_MIN <= at <= WEEKLY_LOGIN_LATEST_MIN:
            return at, None
    return None, (f"{WEEKLY_LOGIN_AT_ENV} is {text!r}, not a time from {_hhmm(WEEKLY_LOGIN_EARLIEST_MIN)} to "
                  f"{_hhmm(WEEKLY_LOGIN_LATEST_MIN)}, so Nova does not ask for Sunday's login")


def ask_minute() -> int | None:
    """When the operator has Nova ask, in minutes past midnight; ``None`` is never."""
    return read_time(os.environ.get(WEEKLY_LOGIN_AT_ENV, ""))[0]


def decide(now: datetime, *, at: int | None, serving: Serving, tries: list[float] | None, prompt_fresh: bool) -> str:
    """``ASK``, or why not. Pure. ``now`` is New York time; ``tries`` are this Sunday's (``None``: the count
    could not be read); ``prompt_fresh``: a phone prompt is open and still good."""
    if at is None:
        return "off"
    minute = now.hour * 60 + now.minute
    if now.weekday() != _SUNDAY:
        return "not_sunday"
    if minute < at:
        return "too_early"
    if minute >= WEEKLY_LOGIN_END_MIN:
        return "too_late"
    if serving.ready:
        if serving.since is None:
            return "gateway_start_unknown"
        reset = now.replace(hour=WEEKLY_LOGIN_RESET_HOUR, minute=0, second=0, microsecond=0)
        if serving.since >= reset.timestamp():
            return "logged_in"
    if tries is None:
        return "count_unreadable"
    if len(tries) >= WEEKLY_LOGIN_TRIES:
        return "tries_used"
    if prompt_fresh:
        return "prompt_open"
    if tries and now.timestamp() - tries[-1] < WEEKLY_LOGIN_RETRY_SEC:
        return "waiting"
    return ASK


def _hhmm(minute: int) -> str:
    return f"{minute // 60:02d}:{minute % 60:02d}"


def _path() -> Path:
    return cache_dir() / WEEKLY_LOGIN_FILE


def read_tries(sunday: str) -> list[float] | None:
    """The tries of ``sunday``; ``[]`` when there is no file or it is about another week; ``None`` when what is
    there cannot be trusted (logged)."""
    path = _path()
    if not path.exists():
        return []
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        if doc["schema_version"] != SCHEMA_VERSION:
            raise ValueError(f"schema_version {doc['schema_version']!r}")
        return [float(ts) for ts in doc["tries"]] if doc["sunday"] == sunday else []
    except (OSError, ValueError, KeyError, TypeError):
        logger.warning("IBKR: %s cannot be read; Sunday's login is not asked for", path, exc_info=True)
        return None


def _write_tries(sunday: str, tries: list[float]) -> None:
    path = _path()
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"schema_version": SCHEMA_VERSION, "sunday": sunday, "tries": tries}), encoding="utf-8")
    os.replace(tmp, path)


def _serving() -> Serving:
    from ibkr import client, gateway_heal, gateway_process, port_diagnostics, safety
    from winapi import processes

    host = os.environ.get("IBKR_HOST", IBKR_HOST)
    if not client.is_ready() and not port_diagnostics.probe_port(host, gateway_heal.port_for_mode(safety.gateway_mode())):
        return Serving(ready=False)
    # One IBKR login serves one Gateway: the newest process is the one that holds it.
    starts = [ts for ts in (processes.created_at(pid) for pid in gateway_process.pids()) if ts is not None]
    return Serving(ready=True, since=max(starts) if starts else None)


def _prompt_fresh() -> bool:
    from ibkr import second_factor

    state = second_factor.current_state()
    return state.pending and not state.stale


def _ask(*, last: bool) -> dict[str, Any]:
    """Start the fresh login, as the desk's own button does, and tell the phone. The door does not change."""
    from ibkr import safety
    from ibkr.gateway_trail import append_event
    from ibkr.launch_gateway import launch_or_focus_gateway
    from phone_notify.tell import tell

    mode = safety.gateway_mode()
    result = launch_or_focus_gateway(mode, force_restart=True, force_fresh_login=True)
    append_event(actor="nova", event="weekly_login", requested=mode, launch_action=str(result.get("action") or ""),
                 note=str(result.get("message") or ""))
    if result.get("ok"):
        logger.warning("IBKR: asked for this week's login; approve it in IBKR Mobile")
        tell("gateway_login", last=last)
    else:
        logger.error("IBKR: this week's login could not be started: %s", result.get("message"))
    return result


def tick(now: float | None = None) -> str:
    """One check: decide, and ask when it is time. Returns the reason. Blocking (it starts the Gateway)."""
    global _last_reason
    from ibkr import client

    clock = datetime.fromtimestamp(time.time() if now is None else now, _ET)
    at = ask_minute()
    if not client.is_enabled():
        reason = "ibkr_off"
    elif at is None or clock.weekday() != _SUNDAY or clock.hour * 60 + clock.minute < at:
        reason = decide(clock, at=at, serving=Serving(False), tries=[], prompt_fresh=False)   # nothing to read yet
    else:
        sunday = clock.date().isoformat()
        tries = read_tries(sunday)
        reason = decide(clock, at=at, serving=_serving(), tries=tries, prompt_fresh=_prompt_fresh())
        if reason == ASK and tries is not None:
            _write_tries(sunday, [*tries, clock.timestamp()])      # counted first: a crash here costs a try, never adds one
            _ask(last=len(tries) + 1 >= WEEKLY_LOGIN_TRIES)
    if reason != _last_reason:
        logger.info("IBKR: Sunday's login: %s", reason)
        _last_reason = reason
    return reason


def status() -> dict[str, Any]:
    """For the diagnostics row: when Nova asks, what is wrong with the time set, and what the last check said."""
    at, problem = read_time(os.environ.get(WEEKLY_LOGIN_AT_ENV, ""))
    return {"at": _hhmm(at) if at is not None else None, "problem": problem, "last": _last_reason}


async def run() -> None:
    """The backend's loop; started only when the operator set the time (``app_runtime_tasks``)."""
    while True:
        try:
            await asyncio.to_thread(tick)
        except Exception:
            logger.exception("IBKR: a check for Sunday's login failed; nothing was asked for by it")
        await asyncio.sleep(WEEKLY_LOGIN_TICK_SEC)
