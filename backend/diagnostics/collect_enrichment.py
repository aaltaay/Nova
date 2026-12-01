"""Diagnostics row for HOD Momo's background quote pass (#891).

The pass backfills volume, change and RVOL for the HOD Momo active set: live Level 1 lines first,
then a budgeted cold snapshot of the rest (``ibkr.background_quotes``). When it failed, the only
trace was a log line. This row says how the last pass went -- whole, partial, deferred, failed --
how long ago, and when it last worked or recovered. A fact Nova does not have reads unknown.

Informational: nothing reads this row to permit or refuse an order.
"""
from __future__ import annotations

from typing import Any

from constants_diagnostics import (
    DIAG_GROUP_MARKET_DATA,
    DIAG_STATE_OFF,
    DIAG_STATE_OK,
    DIAG_STATE_WARN,
)
from diagnostics.rows import row, unknown_row

ROW_ID = "hod_enrichment"
ROW_TITLE = "HOD Momo volume and RVOL backfill"
# A recovery stays in the row's words this long.
RECOVERY_SHOWN_SEC = 1800.0
# A bridge error this close to the failed pass is that pass's own.
_BRIDGE_ERROR_NEAR_SEC = 60.0

_WHAT = ("Every 30 s Nova reads volume, change and RVOL for the HOD Momo active set: from the live "
         "Level 1 lines, then a budgeted IBKR snapshot of at most ten other names. Live prices never "
         "come from this pass, and it never permits or blocks an order.")
_FIX_WAIT = "Nothing to do: the names left out are asked again on the next pass."
_FIX_FAILED = ("Nothing to do for prices: they come from the Level 1 lines. The pass runs again every 30 s; "
               "if it keeps failing, read the Gateway and IBKR feed rows above and the API log "
               "(backend/logs/blast.log, 'snapshot' and 'discovery bridge').")


def _ago(sec: float) -> str:
    sec = max(0.0, float(sec))
    return f"{sec:.0f} s ago" if sec < 120 else f"{sec / 60:.0f} min ago"


def _counts(last: dict[str, Any]) -> str:
    return (f"{last.get('live', 0)} of {last.get('symbols', 0)} names read from live lines, "
            f"{last.get('answered', 0)} of {last.get('asked', 0)} snapshot names priced")


def enrichment_rows(
    *,
    status: dict[str, Any],
    now: float,
    stale_after_sec: float,
    bridge_error: str = "",
    bridge_error_at: float | None = None,
) -> list[dict[str, Any]]:
    """``status`` is ``ibkr.background_quotes.status()``."""
    last = status.get("last")
    evidence = {**status, "checked_at": now, "stale_after_sec": stale_after_sec,
                "bridge_error": bridge_error or None, "bridge_error_at": bridge_error_at or None}
    if not last:
        return [unknown_row(
            id=ROW_ID, group=DIAG_GROUP_MARKET_DATA, title=ROW_TITLE, evidence=evidence,
            why="no pass has finished since this backend started (the first is due about 30 s after start)",
        )]
    age = now - float(last["at"])
    if age > stale_after_sec:
        return [unknown_row(
            id=ROW_ID, group=DIAG_GROUP_MARKET_DATA, title=ROW_TITLE, evidence=evidence,
            why=f"no pass has finished since {_ago(age)} (the last one: {last['outcome']}); "
                "Nova cannot tell whether the loop stopped or is still inside one pass",
        )]

    last_ok_at = status.get("last_ok_at")
    last_ok = f"last good pass {_ago(now - float(last_ok_at))}" if last_ok_at else "last good pass: unknown (none since this backend started)"
    outcome, words, since = last["outcome"], str(last.get("detail") or ""), None
    if outcome == "idle":
        state, detail, fix = DIAG_STATE_OFF, f"nothing to enrich: {words}", "Nothing to do."
    elif outcome == "failed" and last.get("stopped") == "not_connected":
        state, detail, fix = DIAG_STATE_OFF, f"not running: IBKR is not connected ({last_ok})", "Nothing to do here: see the Gateway rows."
    elif outcome == "failed":
        near = bridge_error_at is not None and abs(float(bridge_error_at) - float(last["at"])) <= _BRIDGE_ERROR_NEAR_SEC
        if last.get("stopped") == "bridge" and bridge_error and near:
            words = f"{words}: {bridge_error}"
        runs = int(status.get("failures_in_a_row") or 1)
        state, fix, since = DIAG_STATE_WARN, _FIX_FAILED, status.get("failing_since")
        detail = f"failed {_ago(age)}: {words} ({runs} failed pass{'es' if runs != 1 else ''} in a row; {last_ok})"
    elif outcome == "deferred":
        state, fix = DIAG_STATE_OK, _FIX_WAIT
        detail = f"deferred {_ago(age)}: {words}; nothing was asked of IBKR this pass ({last_ok})"
    elif outcome == "partial":
        state, fix = DIAG_STATE_OK, _FIX_WAIT
        detail = f"partial {_ago(age)}: {_counts(last)}; {words}"
    else:
        state, fix = DIAG_STATE_OK, "Nothing to do."
        detail = f"{_counts(last)}, {_ago(age)}"
        if last.get("waiting"):
            detail += f"; {last['waiting']} more wait their turn"
    recovered_at = status.get("recovered_at")
    if state == DIAG_STATE_OK and recovered_at and now - float(recovered_at) <= RECOVERY_SHOWN_SEC:
        n = int(status.get("recovered_after") or 0)
        failure = status.get("last_failure") or {}
        detail += (f"; recovered {_ago(now - float(recovered_at))} after {n} failed pass{'es' if n != 1 else ''}"
                   + (f" ({failure['detail']})" if failure.get("detail") else ""))
    return [row(id=ROW_ID, group=DIAG_GROUP_MARKET_DATA, title=ROW_TITLE, state=state, detail=detail,
                cause=_WHAT, fix=fix, since=since, evidence=evidence)]
