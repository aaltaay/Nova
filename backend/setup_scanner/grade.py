"""The Five Pillars at the moment a setup arms, and the grade they give it.

Read from what HOD Momo already enriched for the symbol (IBKR price, % change,
relative volume, float) and the catalyst classifier (ADR 024): the News pillar
passes only for a real, company-specific catalyst published since the prior
close -- the same verdict the backfilled history uses, never "any article". A
pillar Nova does not know is ``None`` and never counts as a pass. A float its
own share counts contradict (#532) passes only on shares outstanding, else it
is unknown (``strategy.float_gate``); ``float_note`` says which.
"""
from __future__ import annotations

import logging
import math
from typing import Any

from constants_catalysts import CATALYST_UNCLASSIFIED, CATALYST_VERDICT_CATALYST
from constants_setups import (
    SETUPS_GRADE_A,
    SETUPS_GRADE_B,
    SETUPS_GRADE_C,
    SETUPS_PILLAR_MAX_FLOAT,
    SETUPS_PILLAR_MAX_PRICE,
    SETUPS_PILLAR_MIN_CHANGE_PCT,
    SETUPS_PILLAR_MIN_PRICE,
    SETUPS_PILLAR_MIN_RVOL,
)
from strategy.float_gate import float_for_gate

logger = logging.getLogger(__name__)


def _finite(value: Any) -> float | None:
    """A snapshot number, or None when it is missing or not finite (unknown, never failed)."""
    try:
        x = float(value)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


_CATALYST_KEYS = ("verdict", "category", "strength", "title", "source", "published_ts", "url", "negative_too",
                  "rules_version", "sources_answered", "news_pending", "halt_code")


def news_pillar(catalyst: dict[str, Any] | None) -> bool | None:
    """True for a classified catalyst; None when unknown -- nothing read, news pending behind a halt, a news
    halt nobody could verify (``news_pending`` an explicit None, #897), or only an unclassified company
    headline (right about half the time on the labelled samples); else False."""
    if catalyst is None:
        return None
    if catalyst.get("verdict") == CATALYST_VERDICT_CATALYST:
        return None if catalyst.get("category") == CATALYST_UNCLASSIFIED else True
    return False if catalyst.get("news_pending", False) is False else None


def prior_close(symbol: str) -> float | None:
    """The prior close the scanner board holds for ``symbol``, else its L1 line's tick 9; None when
    neither knows. Memory reads only."""
    try:
        from strategy.symbol_pillars import find_board_row, live_quote, raw_boards

        row, _board = find_board_row(symbol.upper(), raw_boards())
        prev = _finite((row or {}).get("prev_close"))
        if prev is None or prev <= 0:
            prev = _finite((live_quote(symbol.upper()) or {}).get("prev_close"))
    except Exception:
        logger.warning("setup grade: no prior close for %s", symbol, exc_info=True)
        return None
    return prev if prev is not None and prev > 0 else None


def change_pct(symbol: str, snap_change: Any, price: float | None) -> float | None:
    """The move against the prior close, in percent: HOD Momo's own when its snapshot has one, else
    measured from the board's prior close -- the snapshot carries a change only when its IBKR
    snapshot returned a prior close (the pillar was unknown on about 40% of arms, 2026-09-29)."""
    change = _finite(snap_change)
    if change is not None or price is None:
        return change
    prev = prior_close(symbol)
    return None if prev is None else (price / prev - 1.0) * 100.0


def read_pillars(symbol: str, now: float | None = None) -> dict[str, Any]:
    snap = None
    try:
        import hod_momo

        snap = hod_momo.get_ticker_snapshot(symbol)
    except Exception:
        logger.debug("setup grade: no HOD snapshot for %s", symbol, exc_info=True)
    catalyst = None
    try:
        from catalysts import live as catalyst_live

        catalyst = catalyst_live.verdict_for(symbol, now)
    except Exception:
        logger.warning("setup grade: catalyst verdict failed for %s", symbol, exc_info=True)
    price = _finite(getattr(snap, "price", None)) or None
    return {
        "price": price,
        "change_pct": change_pct(symbol, getattr(snap, "change_pct", None), price),
        "rvol": _finite(getattr(snap, "rvol", None)),
        "volume": _finite(getattr(snap, "volume", None)),   # shares today: the liquidity reads it (2026-10-01)
        "float": _finite(getattr(snap, "float_shares", None)),
        "float_contradicted": getattr(snap, "float_contradicted", None),
        "shares_outstanding": _finite(getattr(snap, "shares_outstanding", None)),
        "news": news_pillar(catalyst),
        "headline": (catalyst or {}).get("title"),
        "catalyst": None if catalyst is None else {k: catalyst.get(k) for k in _CATALYST_KEYS},
    }


def _float_pillar(p: dict[str, Any], rules: Any) -> tuple[bool | None, str | None]:
    """The float pillar and, for a contradicted float, the reason it passed or is unknown."""
    max_float = SETUPS_PILLAR_MAX_FLOAT if rules is None else rules.max_float
    passes, why = float_for_gate(p.get("float"), max_float, contradicted=p.get("float_contradicted"),
                                 shares_outstanding=p.get("shares_outstanding"))
    if why is not None:
        return passes, why
    value = p.get("float")
    return (None if value is None else bool(0 < value <= max_float)), None


def float_note(p: dict[str, Any], rules: Any = None) -> str | None:
    """Why a contradicted float's pillar passed or is unknown; None for any other float."""
    return _float_pillar(p, rules)[1]


def pillar_count(checks: dict[str, Any] | None) -> dict[str, int] | None:
    """How many of the pillars pass and how many are known ("C · 1/5"); None without checks."""
    if not checks:
        return None
    values = list(checks.values())
    return {"passed": sum(1 for v in values if v is True), "known": sum(1 for v in values if v is not None),
            "total": len(values)}


def grade(p: dict[str, Any], rules: Any = None) -> tuple[str, dict[str, bool | None]]:
    """A / B / C from the pillars. ``rules`` is a template's ``GradeRules`` (ADR 029);
    None grades on the pre-registered thresholds."""
    lo_px = SETUPS_PILLAR_MIN_PRICE if rules is None else rules.min_price
    hi_px = SETUPS_PILLAR_MAX_PRICE if rules is None else rules.max_price
    min_chg = SETUPS_PILLAR_MIN_CHANGE_PCT if rules is None else rules.min_change_pct
    min_rvol = SETUPS_PILLAR_MIN_RVOL if rules is None else rules.min_rvol

    def ok(value, test):
        return None if value is None else bool(test(value))
    checks = {
        "price": ok(p.get("price"), lambda v: lo_px <= v <= hi_px),
        "change": ok(p.get("change_pct"), lambda v: v >= min_chg),
        "rvol": ok(p.get("rvol"), lambda v: v >= min_rvol),
        "news": p.get("news"),
        "float": _float_pillar(p, rules)[0],
    }
    passed = sum(1 for v in checks.values() if v)
    known = all(v is not None for v in checks.values())
    if known and passed == 5:
        return SETUPS_GRADE_A, checks
    if passed == 4:
        return SETUPS_GRADE_B, checks
    return SETUPS_GRADE_C, checks
