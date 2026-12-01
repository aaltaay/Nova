"""``/api/traders`` (ADR 072, ``traders.md`` "On the wire"): the AI traders' switches and limits. Loopback only;
writes need the desk's API key (``auth.require_agent_key``); the phone is refused by the request guard
(``REMOTE_VIEW_ONLY``).

- ``GET /api/traders`` -- ``{schema_version, generated_at, venue, traders: {claude, brain}, error}``.
- ``PUT /api/traders/{trader}/switch {on}`` -- the ``GET`` shape, or ``409 {reason, error}`` when On is refused;
  ``404 TRADER_UNKNOWN`` for another name.
- ``PUT /api/traders/{trader}/limits {max_shares?, risk_usd?, budget_usd?, flat_by?}`` -- the ``GET`` shape;
  ``400 TRADER_LIMITS_INVALID`` with the rule in words for a value out of its rule or an unknown key; ``503``
  when the file cannot be written; ``404 TRADER_UNKNOWN`` for another name.

Only the operator flips a switch or sets a limit: a request carrying ``X-Agent-Seat`` (Claude's own session) or
``X-Nova-Brain-Session`` (the brain's program) is refused ``TRADER_OPERATOR_ONLY``.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel

from agent_desk.routes import require_local
from auth import require_agent_key
from constants_owners import AI_TRADERS, OWNER_BRAIN
from constants_traders import (
    TRADER_LIMITS_INVALID,
    TRADER_LIMITS_UNSAVED,
    TRADER_OPERATOR_ONLY,
    TRADER_UNKNOWN,
)
from traders import limits, off, switches, view

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/traders", tags=["traders"], dependencies=[Depends(require_local)])


class SwitchBody(BaseModel):
    on: bool


def _refuse(status: int, code: str, text: str) -> HTTPException:
    return HTTPException(status_code=status, detail={"reason": code, "error": text})


def _known(trader: str) -> str:
    """``trader``'s name inside a sentence; ``404 TRADER_UNKNOWN`` for a name Nova has no trader for."""
    if trader not in AI_TRADERS:
        raise _refuse(404, TRADER_UNKNOWN, f"Nova has no trader called {trader!r}: Claude or the brain")
    return switches.said(trader)


@router.get("")
def get_traders() -> dict[str, Any]:
    return view.snapshot()


@router.put("/{trader}/switch", dependencies=[Depends(require_agent_key)])
async def put_switch(trader: str, body: SwitchBody,
                     x_agent_seat: str | None = Header(default=None),
                     x_nova_brain_session: str | None = Header(default=None)) -> dict[str, Any]:
    name = _known(trader)
    if x_agent_seat is not None or x_nova_brain_session is not None:
        raise _refuse(409, TRADER_OPERATOR_ONLY, f"Only you switch {name} On or Off, from the desk.")
    if body.on:
        if why := switches.on_refusal(trader):
            raise _refuse(409, why[0], why[1])
        switches.set_switch(trader, True, "you")
        if trader == OWNER_BRAIN:
            from brain import session as brain_session

            brain_session.event("switch_on", "You switched the brain On")
    elif switches.is_on(trader):
        await off.turn_off(trader, "you")
    else:
        # Off while already Off is still your word for the day: recorded, so the morning wake leaves it alone.
        switches.set_switch(trader, False, "you")
    return view.snapshot()


@router.put("/{trader}/limits", dependencies=[Depends(require_agent_key)])
async def put_limits(trader: str, request: Request,
                     x_agent_seat: str | None = Header(default=None),
                     x_nova_brain_session: str | None = Header(default=None)) -> dict[str, Any]:
    """Save one trader's limits (Settings > Loss limits, its column). The body is read as it was sent, so an
    unknown key is refused in words, never dropped."""
    name = _known(trader)
    if x_agent_seat is not None or x_nova_brain_session is not None:
        raise _refuse(409, TRADER_OPERATOR_ONLY, f"Only you set {name}'s limits, from Settings > Loss limits.")
    try:
        body = await request.json()
    except ValueError as exc:
        raise _refuse(400, TRADER_LIMITS_INVALID, "Send the change as JSON") from exc
    try:
        await asyncio.to_thread(limits.update, trader, body)
    except limits.Invalid as exc:
        raise _refuse(400, TRADER_LIMITS_INVALID, str(exc)) from exc
    except OSError as exc:
        logger.exception("TRADERS: could not save %s's limits", trader)
        raise _refuse(503, TRADER_LIMITS_UNSAVED,
                      f"Nova could not save {name}'s limits ({type(exc).__name__}); they are unchanged") from exc
    return view.snapshot()
