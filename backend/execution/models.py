"""Execution command + receipt models (ADR 007 data contract)."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal

from constants_ibkr import IBKR_ORDER_TIF_DEFAULT

# ``exit_oco``: the exit-only pair -- a stop and one or two targets for shares already held (#681).
Operation = Literal["place", "bracket", "cancel", "replace", "exit_oco"]
Source = Literal[
    "manual",
    "kill",
    "cancel_working",
    "flatten",
    "benchmark",
    "bot",
]
# constants_nova_os.EXECUTION_ORIGINS: which part of Nova sent the order.
Origin = Literal[
    "ticket_flatten",
    "emergency_kill",
    "bot_trip",
    "all_stop",
    "loss_limit",
    "loss_limit_you",
    "loss_limit_bots",     # retired with the Bots line (ADR 072): rows keep the label, nothing sends it
    "loss_limit_claude",   # ADR 072: Claude's loss line's Auto sell -- Claude's shares opened today, Paper only
    "loss_limit_brain",    # ADR 072: the brain's loss line's Auto sell -- the brain's shares opened today, Paper only
    "bot",
    "auto_entry",
    "approve",
    "bot_api",
    "nova_exit",
    "day_cover",
    "margin_call",
    "live_trader",
    "claude",
    "brain",       # ADR 072: the brain's entries, stop moves, closes and cancels through its door, Paper only
    "close_bots",   # the operator's Close on a bots' row (ADR 069), retired with the bots (ADR 072)
    "takeover",     # ADR 072: a switched-off trader's entries, and its exits before your close of a handed stock
]


@dataclass(frozen=True)
class ExecutionCommand:
    """Normalized order mutation. All broker spends enter through this shape."""

    operation: Operation
    idempotency_key: str
    source: Source
    symbol: str | None = None
    side: str | None = None
    qty: float | None = None
    order_type: str = "MKT"
    limit_price: float | None = None
    stop_price: float | None = None
    target_price: float | None = None
    # Two halves (#681, #845): a bracket's or an exit pair's second target, and the shares the first
    # sells (``target1_qty``); the rest sell at ``target2_price``. None: every share at ``target_price``.
    target2_price: float | None = None
    target1_qty: float | None = None
    entry_price: float | None = None
    outside_rth: bool = False
    order_id: int | None = None
    # A ``replace`` that resizes a working stop on Paper or Sim (#1023): the whole shares it now covers.
    resize_qty: float | None = None
    setup: str | None = None
    shares: int | None = None
    skip_risk: bool = False
    reference_price: float | None = None
    client_timing: dict[str, Any] | None = None
    backend_ingress_wall_ns: int | None = None
    # Phase K / ADR 009: explicit short-opening opt-in (never inferred).
    short_entry: bool = False
    # #91: per-order time-in-force for place and every bracket leg. The
    # default keeps callers that never set it on DAY; validate refuses values
    # outside IBKR_ORDER_TIFS. Replace ignores it (keeps the order's own TIF).
    tif: str = IBKR_ORDER_TIF_DEFAULT
    # #816: a practice order's own expiry, in seconds -- the earlier of its TIF's close and its
    # placement plus these, on Paper and Sim (``practice.order_rules.good_for_fields``); a bracket's
    # entry only. Live refuses it (``GOOD_FOR_LIVE``). Replace and cancel ignore it.
    good_for_sec: float | None = None
    # QA R32 / R42: the ticket's Flatten ("flatten"), sent as source flatten.
    # It cancels nothing first, so the door holds it to the position less the
    # closes already working (execution.flatten_intent), under the lock.
    intent: str | None = None
    # The venue the caller means (live | paper | sim). An order id is only meaningful on the
    # venue that issued it, so a cancel or replace of a known id names it, and a desk order names the
    # venue the operator acted on (#1283); the door refuses ``VENUE_CHANGED`` when the desk is
    # elsewhere by the time it runs (audit 2026-09-30).
    expected_venue: str | None = None
    # The venue to send to instead of the desk's: the kill switch's sweep (spec D, #656) and Nova's
    # own closes -- the day cover and the margin call (ADR 048), the Live Trader bot's (ADR 055) and
    # the daily loss limit's Auto sell on any of its lines (ADR 056, ADR 061) -- only: a ``kill`` cancel, or a ``cancel_working``
    # cancel or a protective ``flatten`` place with one of those origins; Live only while IBKR is
    # connected (``execution.venue_door.resolve``).
    target_venue: str | None = None
    # Who in Nova sent it (``Origin``): recorded with the order and shown in the Orders table's
    # "Sent by" so a loss limit's or a bot's order never reads as the operator's own. None for the
    # operator's own ticket. A label, never a permission -- one refusal reads it: a retired sender's new order
    # (ADR 072, ``execution.retired_senders``) never goes; its closes and cancels still do.
    origin: Origin | None = None
    # What the operator's screen showed when they acted (ADR 045): ``action_wall_ms``, the Level 2
    # book's and the quote's versions, the desk's own measures. Only the desk's routes set it; the
    # door refuses a manual priced order from a view that lags (``market_view.gate``).
    view: dict[str, Any] | None = None

    def normalized_symbol(self) -> str | None:
        return self.symbol.upper() if self.symbol else None


@dataclass
class StageTimings:
    """Monotonic-ns deltas from request received (backend entry)."""

    received_ns: int
    validation_completed_ns: int | None = None
    persisted_ns: int | None = None
    broker_sent_ns: int | None = None
    broker_ack_ns: int | None = None
    filled_ns: int | None = None

    def ms_from_received(self, mark_ns: int | None) -> float | None:
        if mark_ns is None or mark_ns < self.received_ns:
            return None
        return (mark_ns - self.received_ns) / 1_000_000.0

    def to_dict(self) -> dict[str, float | None]:
        return {
            "validation_ms": self.ms_from_received(self.validation_completed_ns),
            "persisted_ms": self.ms_from_received(self.persisted_ns),
            "broker_sent_ms": self.ms_from_received(self.broker_sent_ns),
            "broker_ack_ms": self.ms_from_received(self.broker_ack_ns),
            "filled_ms": self.ms_from_received(self.filled_ns),
        }


@dataclass
class ExecutionReceipt:
    ok: bool
    execution_id: str
    operation: Operation
    source: Source
    idempotency_key: str
    error: str | None = None
    reason_code: str | None = None
    mode: str | None = None
    # The desk venue the order was sent on (live | paper | sim), stamped by the execution door.
    # ``mode`` is the broker's label, and "paper" there can also be the legacy Gateway.
    venue: str | None = None
    symbol: str | None = None
    order_id: int | None = None
    parent_order_id: int | None = None
    target_order_id: int | None = None
    stop_order_id: int | None = None
    # The second half's target (#681): a bracket's or an exit pair's; kept in the execution row's payload.
    target2_order_id: int | None = None
    broker_status: str | None = None
    duplicate: bool = False
    timings: StageTimings | None = None
    payload: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        if self.timings is not None:
            d["timings"] = self.timings.to_dict()
            d["timings_ns"] = {
                "received_ns": self.timings.received_ns,
                "validation_completed_ns": self.timings.validation_completed_ns,
                "persisted_ns": self.timings.persisted_ns,
                "broker_sent_ns": self.timings.broker_sent_ns,
                "broker_ack_ns": self.timings.broker_ack_ns,
                "filled_ns": self.timings.filled_ns,
            }
        return d

    def legacy_place_dict(self) -> dict[str, Any]:
        """Shape expected by existing /api/ibkr/order callers."""
        return {
            "ok": self.ok,
            "order_id": self.order_id,
            "error": self.error,
            "reason_code": self.reason_code,
            "mode": self.mode,
            "execution_id": self.execution_id,
            "duplicate": self.duplicate,
            "timings": self.timings.to_dict() if self.timings else None,
            "broker_status": self.broker_status,
            "parent_order_id": self.parent_order_id,
            "target_order_id": self.target_order_id,
            "stop_order_id": self.stop_order_id,
            "target2_order_id": self.target2_order_id,
            "measurement": self.payload.get("measurement"),
        }
