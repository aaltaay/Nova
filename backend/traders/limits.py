"""Each AI trader's limits (ADR 072 decision 7, ``traders.md`` "The limits"): max shares, risk a trade, budget and
flat by. Read here on every ask; Settings' column per trader writes them (``update``, ``PUT
/api/traders/{trader}/limits``).

The file ``trader-limits.json`` in the operator cache, rewritten whole and atomically: ``{schema_version: 1,
traders: {claude: {max_shares, risk_usd, budget_usd, flat_by}, brain: {...}}, set_at}``. Owner: this module. No
file, or a trader or a value missing from it, reads the defaults (Claude's code values before ADR 072); an unknown
version or an unreadable file reads the defaults, logged and stated in ``error`` -- never a silent guess -- and the
next save writes a fresh file. A save changes one trader's values and keeps the other's row as it reads.
"""
from __future__ import annotations

import json
import logging
import math
import re
import threading
import time
from pathlib import Path
from typing import Any

from constants_owners import AI_TRADERS
from constants_traders import (
    TRADER_DEFAULT_BUDGET_USD,
    TRADER_DEFAULT_FLAT_BY,
    TRADER_DEFAULT_MAX_SHARES,
    TRADER_DEFAULT_RISK_USD,
    TRADER_FLAT_BY_EARLIEST,
    TRADER_LIMITS_FILE,
    TRADER_LIMITS_SCHEMA_VERSION,
)

logger = logging.getLogger(__name__)

DEFAULTS: dict[str, Any] = {"max_shares": TRADER_DEFAULT_MAX_SHARES, "risk_usd": TRADER_DEFAULT_RISK_USD,
                            "budget_usd": TRADER_DEFAULT_BUDGET_USD, "flat_by": TRADER_DEFAULT_FLAT_BY}
# Each value's rule: whole numbers in their bounds; flat by an ET time from the open to 15:55.
_BOUNDS = {"max_shares": (1, 10_000), "risk_usd": (1, 10_000), "budget_usd": (100, 1_000_000)}
_NAMES = {"max_shares": "Max shares", "risk_usd": "Risk a trade", "budget_usd": "Budget", "flat_by": "Flat by"}
_HHMM = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
# One save at a time: two boxes saved together would both start from the same file and drop one change.
_save_lock = threading.Lock()


class Invalid(ValueError):
    """A change the limits refuse; the message says the rule."""


def path() -> Path:
    from paths import cache_dir

    return cache_dir() / TRADER_LIMITS_FILE


def problem(key: str, value: Any) -> str | None:
    """The rule a value breaks, in words; None when it keeps it."""
    if key == "flat_by":
        if (not isinstance(value, str) or not _HHMM.match(value)
                or not TRADER_FLAT_BY_EARLIEST <= value <= TRADER_DEFAULT_FLAT_BY):
            return f"Flat by is an ET time from {TRADER_FLAT_BY_EARLIEST} to {TRADER_DEFAULT_FLAT_BY}"
        return None
    low, high = _BOUNDS[key]
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value != int(value):
        return f"{key} is a whole number"
    if not low <= value <= high:
        return f"{key} is between {low:,} and {high:,}"
    return None


def read(at: Path | None = None) -> tuple[dict[str, dict[str, Any]], str | None]:
    """``({trader: limits}, error)``: every AI trader's limits, each value its saved one or its default."""
    target = at or path()
    out = {t: dict(DEFAULTS) for t in AI_TRADERS}
    try:
        doc = json.loads(target.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return out, None
    except (OSError, ValueError) as exc:
        logger.warning("TRADERS: %s is unreadable -- the default limits apply", target, exc_info=True)
        return out, f"Nova could not read the saved trader limits ({type(exc).__name__}), so the defaults apply"
    version = doc.get("schema_version") if isinstance(doc, dict) else None
    if version != TRADER_LIMITS_SCHEMA_VERSION:
        logger.warning("TRADERS: %s has schema_version %s; this build reads %s -- the default limits apply",
                       target, version, TRADER_LIMITS_SCHEMA_VERSION)
        return out, (f"The saved trader limits are version {version}; this Nova reads version "
                     f"{TRADER_LIMITS_SCHEMA_VERSION}, so the defaults apply")
    saved = doc.get("traders") if isinstance(doc.get("traders"), dict) else {}
    for trader in AI_TRADERS:
        row = saved.get(trader) if isinstance(saved.get(trader), dict) else {}
        for key in DEFAULTS:
            if key in row and problem(key, row[key]) is None:
                out[trader][key] = row[key] if key == "flat_by" else int(row[key])
    return out, None


def of(trader: str) -> dict[str, Any]:
    """``trader``'s limits now (its defaults for an unknown or unread file)."""
    return read()[0].get(trader, dict(DEFAULTS))


def budget_usd(trader: str) -> int:
    return int(of(trader)["budget_usd"])


def flat_by_hm(trader: str) -> tuple[int, int]:
    """``trader``'s flat-by time as ``(hour, minute)`` ET."""
    hour, minute = str(of(trader)["flat_by"]).split(":")
    return int(hour), int(minute)


def _said(key: str, why: str) -> str:
    """A rule in the desk's words: "Max shares is between 1 and 10,000"."""
    return why.replace(key, _NAMES[key], 1) if key != "flat_by" else why


def update(trader: str, patch: Any, now: float | None = None) -> dict[str, Any]:
    """Apply ``{max_shares?, risk_usd?, budget_usd?, flat_by?}`` to ``trader`` and save; its limits after.

    ``Invalid`` for an unknown trader or key, or a value out of its rule -- the file is then unchanged;
    ``OSError`` when it cannot be written. The other trader's row is written back as it read. Blocking: call
    it off the event loop."""
    if trader not in AI_TRADERS:
        raise Invalid(f"Nova has no trader called {trader!r}: Claude or the brain")
    if not isinstance(patch, dict) or not patch:
        raise Invalid("Send {max_shares?, risk_usd?, budget_usd?, flat_by?}")
    unknown = sorted(set(patch) - set(DEFAULTS))
    if unknown:
        raise Invalid(f"Unknown limit {', '.join(unknown)}")
    for key, value in patch.items():
        if why := problem(key, value):
            raise Invalid(_said(key, why))
    from capture.manifest_io import write_json_atomic

    with _save_lock:
        rows, _error = read()            # an unreadable file reads the defaults: this save writes a fresh one
        for key, value in patch.items():
            rows[trader][key] = value if key == "flat_by" else int(value)
        ts = time.time() if now is None else float(now)
        write_json_atomic(path(), {"schema_version": TRADER_LIMITS_SCHEMA_VERSION,
                                   "traders": {t: dict(rows[t]) for t in AI_TRADERS}, "set_at": ts})
    logger.info("TRADERS: the operator set %s's limits to %s", trader, rows[trader])
    return dict(rows[trader])
