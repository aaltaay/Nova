"""A Paper desk with Claude and the brain both On, for the traders' end-to-end tests (ADR 072).

The real execution door and the real Paper broker on a scratch account; the market is faked (last / bid / ask by
symbol), the clock is pinned to Wednesday 2026-10-07 10:30 ET, every lane's lines read "up", and the loss limit's
desk day is pinned so its records and the door's read agree whatever the wall clock says.
"""
from __future__ import annotations

import asyncio
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime
from types import SimpleNamespace
from typing import Any, Iterator
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient

from execution.models import ExecutionCommand
from sim.fill_model import Reference
from tests.bot_helpers import headers

ET = ZoneInfo("America/New_York")
KEY = "agent-test-key"


def at(clock: str, day: str = "2026-10-07") -> float:
    return datetime.fromisoformat(f"{day}T{clock}").replace(tzinfo=ET).timestamp()


class Market:
    def __init__(self) -> None:
        self.px = {"SMPL": [4.20, 4.19, 4.21], "GAPX": [1.90, 1.89, 1.91], "MINE": [10.00, 9.99, 10.01]}
        self.prints: list[tuple[float, float]] = []
        self.now = at("10:30:00")

    def reference(self, symbol):
        got = self.px.get(symbol)
        return Reference(*got, live=True) if got else Reference(None, live=True)

    def admission(self, symbol):
        return (True, "OK", None) if symbol in self.px else (False, "dark", "PRACTICE_NO_LIVE_PRINT")

    def prints_between(self, symbol, after_ts, through_ts):
        return [p for p in self.prints if after_ts < p[0] <= through_ts]

    def bid_at(self, symbol, ts):
        return self.px[symbol][1]

    def now_ts(self):
        return self.now

    def session_close_ts(self, ts):
        return ts + 86_400

    def mark(self, symbol: str, last: float) -> None:
        """Move ``symbol`` to ``last`` with a one-cent spread around it."""
        self.px[symbol] = [last, round(last - 0.01, 4), round(last + 0.01, 4)]


@contextmanager
def desk(monkeypatch) -> Iterator[SimpleNamespace]:
    """The desk on Paper and armed, both switches On, the view lock clear."""
    import ibkr.depth as depth_mod
    import market
    from agent_trader import clock as agent_clock
    from agent_trader import lines, seat, watcher
    from execution import inflight, service, telemetry
    from ibkr import client as ibkr_client
    from ibkr import safety
    from ibkr import tape_stream
    from line_lanes import lanes as lane_table
    from loss_limit import settings, state, watch
    from market_view import gate
    from practice import broker as practice_broker
    from practice.broker import for_venue, reset_for_tests as reset_brokers
    from short_sale import whatif
    from sim.mode import reset_for_tests as reset_venue, set_venue
    from traders import switches

    def fresh() -> None:
        for mod in (service, inflight, telemetry, settings, state, watch, seat, lines, watcher):
            mod.reset_for_tests()

    reset_venue()
    reset_brokers()
    fresh()
    m = Market()
    monkeypatch.setattr(practice_broker, "LiveReference", lambda: m)
    monkeypatch.setattr("practice.reference.LiveReference", lambda: m)
    set_venue("paper")
    safety.set_armed(True, reason="test")
    monkeypatch.setattr(ibkr_client, "is_ready", lambda: True)

    async def _no_answer(*args, **kwargs):
        return None

    async def _noop(symbol):
        return None

    async def _hold(symbol):
        lane_table._lanes = replace(lane_table.table(), claude=symbol.upper())   # Claude's lane, both lines up
        return None

    monkeypatch.setattr(whatif, "request", lambda *a, **k: False)
    monkeypatch.setattr(whatif, "ask", _no_answer)
    monkeypatch.setattr(market, "now_et", lambda: datetime.fromtimestamp(m.now, tz=ET))
    monkeypatch.setattr(agent_clock, "now", lambda: m.now)
    monkeypatch.setattr(gate, "desk_lock", lambda symbol, **kw: None)
    monkeypatch.setattr(lane_table, "_ask", _noop)                    # no IBKR here: a lane's lines are "up" below
    monkeypatch.setattr(lane_table, "_end", lambda symbol: None)
    monkeypatch.setattr(lines, "acquire", _hold)
    monkeypatch.setattr(depth_mod, "is_live", lambda s: s.upper() in lane_table.table().stocks())
    monkeypatch.setattr(tape_stream, "is_subscribed", lambda s: s.upper() in lane_table.table().stocks())
    # One desk day for the loss limit's records, whatever clock a caller reads them on.
    monkeypatch.setattr(state, "desk_day", lambda ts: ("2026-10-07", at("04:00:00", "2026-10-08")))
    monkeypatch.setenv("NOVA_API_KEY", KEY)
    monkeypatch.setenv("NOVA_API_HOST", "127.0.0.1")
    from main import app

    switches.set_switch("claude", True, "test")
    switches.set_switch("brain", True, "test")
    try:
        yield SimpleNamespace(market=m, broker=for_venue("paper"), client=TestClient(app), key=headers(KEY))
    finally:
        fresh()
        reset_brokers()
        reset_venue()


def send(**kw: Any) -> Any:
    """One command through the real execution door; the receipt."""
    from execution import service

    base = dict(operation="place", idempotency_key=f"t-{send.n}", skip_risk=True)
    send.n += 1
    return asyncio.run(service.execute(ExecutionCommand(**{**base, **kw}), wait_ack=False))


send.n = 0


def buy(symbol: str, qty: float, limit: float, *, origin: str | None = None) -> Any:
    """A marketable limit buy: yours with no ``origin``, else that trader's (source ``bot``, as its door sends)."""
    return send(source="bot" if origin else "manual", origin=origin, symbol=symbol, side="BUY", qty=float(qty),
                order_type="LMT", limit_price=limit, expected_venue="paper")


def claude_seat(p: SimpleNamespace, symbol: str = "SMPL") -> dict[str, str]:
    """Claude takes its seat and names ``symbol``; the headers its writes carry."""
    got = p.client.post("/api/agent/trader/seat", headers=p.key)
    assert got.status_code == 200, got.text
    h = {**p.key, "X-Agent-Seat": got.json()["token"]}
    watched = p.client.post("/api/agent/trader/watch", headers=h, json={"symbol": symbol})
    assert watched.status_code == 200, watched.text
    return h


def brain_door(p: SimpleNamespace, symbol: str | None = "GAPX", sid: str = "brain-1") -> dict[str, str]:
    """The brain's program claims its door and names ``symbol``; the headers its writes carry."""
    h = {**p.key, "X-Nova-Brain-Session": sid}
    got = p.client.post("/api/brain/claim", headers=h)
    assert got.status_code == 200, got.text
    if symbol:
        watched = p.client.post("/api/brain/watch", headers=h, json={"symbol": symbol, "why": "first +50% print"})
        assert watched.status_code == 200, watched.text
    return h


def trip_now(line: str, *, loss: float, limit: int, account: str = "paper") -> None:
    """Write ``line``'s trip for today, as the watcher would."""
    import time

    from loss_limit import state

    state.write(account, {"tripped_at": time.time(), "tripped_loss": loss, "limit_usd": limit}, line=line)


def watch_twice(account: str = "paper") -> None:
    """The watcher's pass on ``account``, twice across the line's 10-second wait, from the account's own count."""
    import time

    from loss_limit import accounts, watch

    t = time.time()
    for when in (t - 11.0, t):
        asyncio.run(watch.check(account, accounts.read(account, when), when))
