"""No new buys: the order an account refuses after a daily loss line, and the words (ADR 056, ADR 063, ADR 072).

``execution.service`` asks ``buy_refusal`` with the door's own venue for every place, bracket or
exit pair from a non-protective source, whoever sent it: a BUY, and a SELL that opens a
short. Selling what is held, a BUY that covers a short (ADR 048), cancels, Flatten and KILL are
never refused. The sensors ask ``stopped`` for your side.

Which line holds whom (ADR 072 decision 8): the Account line's trip holds every new entry on the account --
yours, Claude's and the brain's. The You line holds only yours; Claude's line only orders stamped
``origin: "claude"``; the brain's only ``origin: "brain"`` (``actor_of``). Your buys are refused only while No new
buys is checked and a line that holds you tripped today; raising a limit, turning a line off or unchecking No
new buys clears the trips (``loss_limit.state.clear``).

**A trader's line is its day stop.** Once Claude's or the brain's own line tripped today, that trader's new
entries are refused whatever No new buys says (``line_trip``, ``trader_trip``): the checkbox is yours, and
unchecking it never lifts an AI trader's day stop. Raising the trader's line, or emptying its box, does.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from constants_loss_limit import (
    LOSS_LIMIT_LINE_ACCOUNT,
    LOSS_LIMIT_LINE_BRAIN,
    LOSS_LIMIT_LINE_CLAUDE,
    LOSS_LIMIT_LINE_YOU,
    LOSS_LIMIT_REASON_NO_NEW_BUYS,
    LOSS_LIMIT_TRADER_ACCOUNT,
    LOSS_LIMIT_TRADER_LINES,
)

_ET = ZoneInfo("America/New_York")
_NAMES = {"live": "Live", "paper": "Paper", "sim": "Sim"}
_PROTECTIVE = frozenset({"kill", "cancel_working", "flatten"})
STILL_WORKS = "Selling what you hold, covering a short, cancels, Flatten and KILL still work."
TO_BUY_AGAIN = "To buy again, raise the limit or uncheck No new buys in Settings > Loss limits."


def _trader_words(name: str, said: str) -> dict[str, str]:
    """A trader's line in words; ``name`` starts a sentence ("The brain"), ``said`` sits inside one ("the brain")."""
    return {"reached": f"{name}'s daily loss limit reached", "down": f"{said}'s trades down", "limit": "its",
            "held": f"{said} is done for today", "still": "; your own buys still work",
            "works": "Its open trade keeps its exits, and its closes and cancels still work.",
            "again": f"To let {said} trade again today, raise {said}'s limit in Settings > Loss limits."}


# Each line in words: what reached it, whose loss, whose limit, who may not buy, who still may.
_LINE_WORDS = {
    LOSS_LIMIT_LINE_ACCOUNT: {"reached": "Daily loss limit reached", "down": "down", "limit": "your",
                              "held": "no new buys", "still": "", "works": STILL_WORKS, "again": TO_BUY_AGAIN},
    LOSS_LIMIT_LINE_YOU: {"reached": "Your trades' daily loss limit reached", "down": "your trades down",
                          "limit": "your", "held": "no new buys of yours",
                          "still": "; Claude and the brain still trade", "works": STILL_WORKS,
                          "again": "To buy again, raise your trades' limit or uncheck No new buys in "
                                   "Settings > Loss limits."},
    LOSS_LIMIT_LINE_CLAUDE: _trader_words("Claude", "Claude"),
    LOSS_LIMIT_LINE_BRAIN: _trader_words("The brain", "the brain"),
}


def account_name(account: str | None) -> str:
    return _NAMES.get(str(account), str(account))


def money(value: float | None) -> str:
    if value is None:
        return "unknown"
    text = f"{abs(float(value)):,.2f}"
    return f"${text[:-3] if text.endswith('.00') else text}"


def actor_of(source: str | None, origin: str | None = None) -> str:
    """Whose order an opening command is, from its own stamps: ``claude`` or ``brain`` for an order stamped with
    that origin, else ``you``. A retired bot's order never reaches here: the door refuses it first
    (``execution.retired_senders``)."""
    del source  # the origin alone names an AI trader; kept so callers pass the order's own stamps
    return origin if origin in LOSS_LIMIT_TRADER_LINES else LOSS_LIMIT_LINE_YOU


def _clock(epoch: Any) -> str | None:
    if not isinstance(epoch, (int, float)) or isinstance(epoch, bool):
        return None
    return f"{datetime.fromtimestamp(float(epoch), tz=_ET):%H:%M} ET"


def _until(epoch: float) -> str:
    end = datetime.fromtimestamp(epoch, tz=_ET)
    return f"{end:%H:%M} ET {end:%a} {end:%b} {end.day}"


def line_trip(account: str, line: str, now: float | None = None) -> dict[str, Any] | None:
    """``{account, line, tripped_at, loss, limit_usd, until, text}`` when ``line`` tripped on ``account`` today,
    whatever No new buys says."""
    from loss_limit import state

    row = state.record(account, now, line=line)
    if not row.get("tripped_at"):
        return None
    words = _LINE_WORDS[line]
    end = state.until(now)
    when = _clock(row.get("tripped_at"))
    said = f"{words['reached']} on {account_name(account)}" + (f" at {when}" if when else "")
    said += (f" ({words['down']} {money(row.get('tripped_loss'))} against {words['limit']} "
             f"{money(row.get('limit_usd'))} limit)")
    return {"account": account, "line": line, "tripped_at": row.get("tripped_at"), "loss": row.get("tripped_loss"),
            "limit_usd": row.get("limit_usd"), "until": end,
            "text": f"{said}: {words['held']} until {_until(end)}{words['still']}. {words['works']} {words['again']}"}


def line_stop(account: str, line: str, now: float | None = None) -> dict[str, Any] | None:
    """``line_trip`` while ``line`` stops new entries on ``account``: your lines (the Account line and the You
    line) only while No new buys is checked; a trader's own line always -- it is its day stop."""
    from loss_limit import settings

    if line not in LOSS_LIMIT_TRADER_LINES and not settings.current()["no_new_buys"]:
        return None
    return line_trip(account, line, now)


def trader_trip(trader: str, now: float | None = None) -> dict[str, Any] | None:
    """``trader``'s own line's trip today on the account it trades (Paper), or None: its day stop was reached."""
    if trader not in LOSS_LIMIT_TRADER_LINES:
        return None
    return line_trip(LOSS_LIMIT_TRADER_ACCOUNT, trader, now)


def stopped(account: str | None, now: float | None = None, *, actor: str) -> dict[str, Any] | None:
    """The stop holding ``actor``'s (``you`` | ``claude`` | ``brain``) new entries on ``account``, or None while
    they are open: the Account line's trip, which holds everyone, else ``actor``'s own line's."""
    if account is None:
        return None
    for line in (LOSS_LIMIT_LINE_ACCOUNT, actor):
        held = line_stop(account, line, now)
        if held is not None:
            return held
    return None


def buys_stopped(account: str | None, now: float | None = None, *, actor: str) -> bool:
    return stopped(account, now, actor=actor) is not None


def buy_refusal(
    side: str | None,
    source: str | None,
    venue: str | None,
    *,
    short_entry: bool = False,
    covers: bool = False,
    origin: str | None = None,
) -> dict[str, Any] | None:
    """``{code, text}`` when ``venue`` refuses this order after a loss line, else None.

    It refuses what opens or adds: a BUY that covers nothing, or a SELL that opens a short -- held by
    the Account line, or by the line of whoever the order's origin names (``actor_of``). The Account line holds
    Claude and the brain too (ADR 072 decision 8; ADR 068's exception for ``origin: "claude"`` is gone)."""
    upper = (side or "").upper()
    opens = (upper == "BUY" and not covers) or (upper == "SELL" and short_entry)
    if not opens or source in _PROTECTIVE:
        return None
    held = stopped(venue, actor=actor_of(source, origin))
    if held is None:
        return None
    return {"code": LOSS_LIMIT_REASON_NO_NEW_BUYS, "text": held["text"]}
