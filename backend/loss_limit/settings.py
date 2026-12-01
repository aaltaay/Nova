"""The operator's daily loss limit setting: four lines, Warn me, No new buys, Auto sell (ADR 056, ADR 063, ADR 072).

The file ``loss-limit.json`` in the operator cache (``architecture/schema/loss-limit.md``):
``{schema_version: 3, limit_usd, you_usd, claude_usd, brain_usd, warn, no_new_buys, auto_sell, set_at}``.
``limit_usd`` is the Account line; ``you_usd`` your trades' line; ``claude_usd`` and ``brain_usd`` each AI trader's
line, which is its day stop. A side line's null is no line. Owner: this module. Invalidation: rewritten whole on
every change.

No file reads the defaults ($2,000 on the Account line, no You line, $500 each for Claude and the brain, Warn me
and No new buys on, Auto sell off). Older files read with the operator's own values unchanged:

- version 1 -- the one line ADR 056 saved -- is the Account line with its checkboxes, no You line;
- version 2 -- ADR 063's three lines -- keeps the Account line, the You line and the checkboxes; its Bots line is
  dropped (``notes`` says so when it held dollars), because the bots are retired (ADR 072).

Both give Claude and the brain their default line; the next save writes version 3. An unknown version or an
unreadable file reads the defaults, logged and stated in ``error`` -- never a silent guess -- and the next save
writes a fresh file.
"""
from __future__ import annotations

import json
import logging
import math
import threading
import time
from pathlib import Path
from typing import Any

from constants_loss_limit import (
    LOSS_LIMIT_DEFAULT_AUTO_SELL,
    LOSS_LIMIT_DEFAULT_NO_NEW_BUYS,
    LOSS_LIMIT_DEFAULT_USD,
    LOSS_LIMIT_DEFAULT_WARN,
    LOSS_LIMIT_FILE,
    LOSS_LIMIT_LINE_ACCOUNT,
    LOSS_LIMIT_LINE_KEYS,
    LOSS_LIMIT_LINE_YOU,
    LOSS_LIMIT_MAX_USD,
    LOSS_LIMIT_MIN_USD,
    LOSS_LIMIT_RETIRED_BOTS_KEY,
    LOSS_LIMIT_SCHEMA_VERSION,
    LOSS_LIMIT_SIDES,
    LOSS_LIMIT_TRADER_DEFAULT_USD,
    LOSS_LIMIT_TRADER_LINES,
)

logger = logging.getLogger(__name__)

FLAGS = ("warn", "no_new_buys", "auto_sell")
SIDE_KEYS = tuple(LOSS_LIMIT_LINE_KEYS[side] for side in LOSS_LIMIT_SIDES)    # you_usd, claude_usd, brain_usd
YOU_KEY = LOSS_LIMIT_LINE_KEYS[LOSS_LIMIT_LINE_YOU]
TRADER_KEYS = tuple(LOSS_LIMIT_LINE_KEYS[line] for line in LOSS_LIMIT_TRADER_LINES)   # claude_usd, brain_usd
_KEYS = ("limit_usd", *SIDE_KEYS, *FLAGS)
_V1, _V2 = 1, 2
_NAMES = {"limit_usd": "The daily loss limit", "you_usd": "Your trades' limit", "claude_usd": "Claude's limit",
          "brain_usd": "The brain's limit"}
BOTS_RETIRED = "The Bots line is retired (ADR 072)"
_SEND = "Send {limit_usd?, you_usd?, claude_usd?, brain_usd?, warn?, no_new_buys?, auto_sell?}"

_lock = threading.Lock()
# Held across one save's read, change, write and publish: two saves at once (the desk saving a box and a
# checkbox together, each off the event loop) would both start from the same ``before`` and drop one change,
# and would share ``write_json_atomic``'s temp file.
_save_lock = threading.Lock()
_loaded_from: Path | None = None
_saved: dict[str, Any] | None = None    # None with no file, or one this build cannot use
_error: str | None = None
_notes: list[str] = []                  # what reading an older file dropped, until the next save


class Invalid(ValueError):
    """A change this setting refuses; the message says the rule."""


def defaults() -> dict[str, Any]:
    return {"limit_usd": LOSS_LIMIT_DEFAULT_USD, YOU_KEY: None,
            **{key: LOSS_LIMIT_TRADER_DEFAULT_USD for key in TRADER_KEYS},
            "warn": LOSS_LIMIT_DEFAULT_WARN, "no_new_buys": LOSS_LIMIT_DEFAULT_NO_NEW_BUYS,
            "auto_sell": LOSS_LIMIT_DEFAULT_AUTO_SELL}


def line_limit(current: dict[str, Any], line: str) -> int | None:
    """``line``'s dollars in ``current`` (``current()``'s shape); None when that line is off."""
    value = current.get(LOSS_LIMIT_LINE_KEYS[line])
    return None if value is None else int(value)


def path() -> Path:
    from paths import cache_dir

    return cache_dir() / LOSS_LIMIT_FILE


def _limit_problem(value: Any, key: str = "limit_usd") -> str | None:
    name = _NAMES[key]
    if value is None and key != "limit_usd":
        return None                                  # no line for that side
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return f"{name} is a dollar amount" + ("" if key == "limit_usd" else ", or null for no line")
    if value != int(value):
        return f"{name} is whole dollars"
    if not LOSS_LIMIT_MIN_USD <= value <= LOSS_LIMIT_MAX_USD:
        return f"{name} is between ${LOSS_LIMIT_MIN_USD:,} and ${LOSS_LIMIT_MAX_USD:,}"
    return None


def _upgraded(doc: dict[str, Any], version: Any) -> tuple[dict[str, Any], list[str]] | None:
    """``doc`` in version 3's keys with what the upgrade dropped, or None for a version this build does not read.

    The operator's own Account line, You line and checkboxes are never touched; Claude and the brain get their
    default line, because the file was written before they had one."""
    trader_defaults = {key: LOSS_LIMIT_TRADER_DEFAULT_USD for key in TRADER_KEYS}
    if version == _V1:
        # ADR 056's one line is the Account line, unchanged; no You line until the operator sets one.
        return {**doc, YOU_KEY: None, **trader_defaults}, []
    if version == _V2:
        notes = []
        bots = doc.get(LOSS_LIMIT_RETIRED_BOTS_KEY)
        if bots is not None:
            notes.append(f"{BOTS_RETIRED}: its limit was dropped. Claude and the brain each have their own line now.")
        return {**{k: v for k, v in doc.items() if k != LOSS_LIMIT_RETIRED_BOTS_KEY}, **trader_defaults}, notes
    if version == LOSS_LIMIT_SCHEMA_VERSION:
        # A trader's key left out of the file is its default; only an explicit null is no line.
        return {**trader_defaults, **doc}, []
    return None


def read(at: Path) -> tuple[dict[str, Any] | None, str | None, list[str]]:
    """``(saved, error, notes)``: ``(None, None, [])`` with no file; ``(None, why, [])`` for one this build cannot
    use; ``notes`` says what reading an older version dropped."""
    try:
        doc = json.loads(at.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None, None, []
    except (OSError, ValueError) as exc:
        logger.warning("LOSS LIMIT: %s is unreadable -- the defaults apply", at, exc_info=True)
        return None, f"Nova could not read the saved loss limit ({type(exc).__name__}), so the defaults apply", []
    version = doc.get("schema_version") if isinstance(doc, dict) else None
    upgraded = _upgraded(doc, version) if isinstance(doc, dict) else None
    if upgraded is None:
        logger.warning("LOSS LIMIT: %s has schema_version %s; this build reads %s -- the defaults apply",
                       at, version, LOSS_LIMIT_SCHEMA_VERSION)
        return None, (f"The saved loss limit is version {version}; this Nova reads version "
                      f"{LOSS_LIMIT_SCHEMA_VERSION}, so the defaults apply"), []
    doc, notes = upgraded
    problem = any(_limit_problem(doc.get(key), key) for key in ("limit_usd", *SIDE_KEYS))
    if problem or any(not isinstance(doc.get(flag), bool) for flag in FLAGS):
        logger.warning("LOSS LIMIT: %s holds a value this build cannot use -- the defaults apply", at)
        return None, "The saved loss limit holds a value Nova cannot use, so the defaults apply", []
    set_at = doc.get("set_at")
    return {"limit_usd": int(doc["limit_usd"]),
            **{key: None if doc.get(key) is None else int(doc[key]) for key in SIDE_KEYS},
            **{flag: doc[flag] for flag in FLAGS},
            "set_at": float(set_at) if isinstance(set_at, (int, float)) else None}, None, notes


def ensure_loaded() -> None:
    global _loaded_from, _saved, _error, _notes
    target = path()
    if _loaded_from == target:
        return
    saved, error, notes = read(target)
    with _lock:
        _loaded_from, _saved, _error, _notes = target, saved, error, notes


def current() -> dict[str, Any]:
    """``{limit_usd, you_usd, claude_usd, brain_usd, warn, no_new_buys, auto_sell, set_at, source, error, notes}``."""
    ensure_loaded()
    saved, error, notes = _saved, _error, list(_notes)
    if saved is None:
        return {**defaults(), "set_at": None, "source": "default", "error": error, "notes": notes}
    return {**saved, "source": "operator", "error": None, "notes": notes}


def update(patch: Any, now: float | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    """Apply ``{limit_usd?, you_usd?, claude_usd?, brain_usd?, warn?, no_new_buys?, auto_sell?}`` and save;
    ``(before, after)``.

    ``Invalid`` for a value out of its rule, an unknown key or the retired ``bots_usd``; ``OSError`` when the file
    cannot be written -- the setting is then unchanged. Blocking: call it off the event loop. One save at a time
    (``_save_lock``), so saves sent together each keep their change."""
    if not isinstance(patch, dict) or not patch:
        raise Invalid(_SEND)
    if LOSS_LIMIT_RETIRED_BOTS_KEY in patch:
        raise Invalid(f"{BOTS_RETIRED}: Claude and the brain each have their own line (claude_usd, brain_usd)")
    unknown = sorted(set(patch) - set(_KEYS))
    if unknown:
        raise Invalid(f"Unknown setting {', '.join(unknown)}")
    with _save_lock:
        return _update_locked(patch, now)


def _update_locked(patch: dict[str, Any], now: float | None) -> tuple[dict[str, Any], dict[str, Any]]:
    global _loaded_from, _saved, _error, _notes
    before = current()
    after = {key: before[key] for key in _KEYS}
    for key in ("limit_usd", *SIDE_KEYS):
        if key in patch:
            problem = _limit_problem(patch[key], key)
            if problem:
                raise Invalid(problem)
            after[key] = None if patch[key] is None else int(patch[key])
    for flag in FLAGS:
        if flag in patch:
            if not isinstance(patch[flag], bool):
                raise Invalid(f"{flag} is true or false")
            after[flag] = patch[flag]
    from capture.manifest_io import write_json_atomic

    ts = time.time() if now is None else float(now)
    target = path()
    write_json_atomic(target, {"schema_version": LOSS_LIMIT_SCHEMA_VERSION, **after, "set_at": ts})
    with _lock:
        _loaded_from, _saved, _error, _notes = target, {**after, "set_at": ts}, None, []
    logger.info("LOSS LIMIT: the operator set %s", after)
    return before, current()


def lines_on(current: dict[str, Any]) -> list[str]:
    """The lines set now: the Account line always; You, Claude and the brain when they have dollars."""
    return [LOSS_LIMIT_LINE_ACCOUNT, *(side for side in LOSS_LIMIT_SIDES if line_limit(current, side) is not None)]


def reset_for_tests() -> None:
    global _loaded_from, _saved, _error, _notes
    with _lock:
        _loaded_from, _saved, _error, _notes = None, None, None, []
