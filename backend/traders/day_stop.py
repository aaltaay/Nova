"""An AI trader's day stop is its own loss line (ADR 072 decision 8, ``loss-limit.md`` "Four lines").

Claude's and the brain's separate -$500 in code are gone: each trader's line in Settings > Loss limits
(``claude_usd``, ``brain_usd``; $500 until you set it, empty for no line) is the one number. A trader is **done
for today** -- no new entry until 04:00 ET, On refused ``TRADER_DAY_STOP``, its open trade keeps its exits -- when:

- its line tripped today on the account it trades (Paper): the loss stayed at or past the line for the line's
  10 seconds (``loss_limit.watch``). The trip holds until the next trading day, or until you raise the line; or
- its day is at or past the line right now. The door asks this for every entry, so a new trade is refused in the
  same second the line is reached -- as the code's day stop was -- and never waits out the 10 seconds.

Whatever No new buys says: that checkbox is yours and never lifts a trader's day stop.
"""
from __future__ import annotations

from typing import Any

from constants_owners import OWNER_NAMES


def limit_usd(trader: str) -> int | None:
    """``trader``'s line in whole dollars now; None when it has no line (its box in Settings is empty)."""
    from loss_limit import settings

    return settings.line_limit(settings.current(), trader)


def trip(trader: str, now: float | None = None) -> dict[str, Any] | None:
    """``trader``'s line's trip today (``loss_limit.gate.line_trip``'s shape), or None."""
    from loss_limit import gate

    return gate.trader_trip(trader, now)


def refusal(trader: str, pnl: float | None, now: float | None = None) -> str | None:
    """Why ``trader`` is done for today, or None. ``pnl`` is its day so far on its own book (None: not read)."""
    name = OWNER_NAMES.get(trader, trader)
    tripped = trip(trader, now)
    if tripped is not None:
        from loss_limit import gate

        return (f"{name} is done for today: its daily loss limit ({gate.money(tripped.get('limit_usd'))}) was "
                f"reached (down {gate.money(tripped.get('loss'))}). No new entry until 04:00 ET on the next trading "
                "day, or until you raise its limit in Settings > Loss limits.")
    limit = limit_usd(trader)
    if limit is not None and pnl is not None and pnl <= -float(limit):
        return f"{name} is done for today: ${pnl:,.2f} reached its ${-limit:,.0f} day stop"
    return None


def today(trader: str, now: float | None = None) -> dict[str, Any]:
    """``{loss_limit_usd, tripped_at}`` for the trader's pill and panel: its line as a negative number, the wire's
    sign for a day stop (None with no line), and when it tripped today."""
    limit = limit_usd(trader)
    tripped = trip(trader, now)
    return {"loss_limit_usd": None if limit is None else -float(limit),
            "tripped_at": None if tripped is None else tripped.get("tripped_at")}
