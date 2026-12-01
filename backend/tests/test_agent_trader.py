"""Claude's seat on Paper (ADR 068): the seat and its lease, the Level 2 line kept for it, its limits, and its
orders end to end through the real execution door and the real Paper broker on a scratch account.

The market is faked (last / bid / ask by symbol, prints for a break); the clock is pinned to Wednesday 2026-10-07.
"""
from __future__ import annotations

import asyncio
import json
from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from agent_trader import clock as agent_clock
from agent_trader import ledger, lines, rules, seat, view, watcher
from agent_trader.constants_agent_trader import AGENT_LEASE_SEC, SEAT_IN, SEAT_SET, SEAT_WAITING
from execution import inflight, service, telemetry
from execution import venue_door
from execution.models import ExecutionCommand
from ibkr import client as ibkr_client
from ibkr import safety as _safety
from practice import broker as practice_broker
from practice.broker import for_venue, reset_for_tests as reset_brokers
from sim.fill_model import Reference
from sim.mode import reset_for_tests as reset_venue, set_venue
from tests.bot_helpers import headers

ET = ZoneInfo("America/New_York")


def at(clock: str, day: str = "2026-10-07") -> float:
    return datetime.fromisoformat(f"{day}T{clock}").replace(tzinfo=ET).timestamp()


@pytest.fixture(autouse=True)
def _fresh_seat():
    seat.reset_for_tests()
    lines.reset_for_tests()
    watcher.reset_for_tests()
    yield
    seat.reset_for_tests()
    lines.reset_for_tests()
    watcher.reset_for_tests()


# -- the seat ---------------------------------------------------------------------------------------------
def test_one_holder_at_a_time_and_a_lapsed_lease_frees_the_seat():
    token, _ = seat.claim(now=1000.0)
    none, taken = seat.claim(now=1000.0 + AGENT_LEASE_SEC - 1)
    assert none is None and taken.code == "AGENT_SEAT_TAKEN"
    assert seat.refusal("not-the-token").status == 403
    assert seat.refusal(token) is None and seat.beat("not-the-token") is not None
    assert seat.lapsed(1000.0 + AGENT_LEASE_SEC + 1)
    second, why = seat.claim(now=1000.0 + AGENT_LEASE_SEC + 1)
    assert why is None and second != token


def test_the_seat_survives_a_restart_and_refuses_a_file_it_does_not_know():
    token, _ = seat.claim(now=1000.0)
    seat.set_symbol("SMPL", now=1001.0)
    seat.reset_for_tests()                                   # a restart: the state is read back from the file
    assert seat.holder() == token and seat.symbol() == "SMPL"
    seat.path().write_text(json.dumps({"schema_version": 99, "holder": "x"}), encoding="utf-8")
    seat.reset_for_tests()
    assert seat.holder() is None                              # an unknown file starts with the seat off


# -- Claude's lane (ADR 071 decision 5) ---------------------------------------------------------------------
def test_claudes_status_never_carries_an_exceptions_text(monkeypatch):
    """CodeQL on PR #1239: a failed Paper read says fixed words; the detail goes to the log only."""
    def _boom():
        raise ledger.ReadError("Traceback ... C:/secret/path.py line 12")

    monkeypatch.setattr(ledger, "fills_today", _boom)
    assert view.status()["read_error"] == ledger.UNREAD_TEXT
    assert rules.day_refusal(0, 0.0) is None


def test_the_depth_door_opens_only_a_stock_a_lane_is_on_and_claudes_is_one(monkeypatch):
    """ADR 071: the real ``subscribe_async`` refuses a live line for a stock no lane is on, in the lanes' words, and
    opens Claude's lane's stock -- no desk cap of 2, no reservation arithmetic."""
    import importlib

    import ibkr.client as client_mod
    import ibkr.depth as depth_mod
    from line_lanes import lanes
    from line_lanes.table import CLAUDE
    from tests.test_depth_stability import _FakeContract, _FakeIb

    importlib.reload(depth_mod)
    depth_mod.reset_all()
    fake_ib = _FakeIb()
    monkeypatch.setattr(client_mod, "is_connected", lambda: True)
    monkeypatch.setattr(client_mod, "is_ready", lambda: True)
    monkeypatch.setattr(client_mod, "get_ib", lambda: fake_ib)
    monkeypatch.setattr(depth_mod, "_load_ib_types", lambda: True)
    monkeypatch.setattr(depth_mod, "_Stock", lambda symbol, *a, **k: _FakeContract(0, symbol))
    depth_mod._subscribe_lock = None
    lanes.enforce(True)
    refused = asyncio.run(depth_mod.subscribe_async("RUNR"))
    assert refused["ok"] is False and refused["lane"] is True and "No lane is on RUNR" in refused["error"]
    assert depth_mod.subscribed_symbols() == []
    lanes._lanes = lanes.table().__class__(claude="SMPL")             # the seat named SMPL
    assert asyncio.run(depth_mod.subscribe_async("SMPL"))["ok"]
    assert depth_mod.subscribed_symbols() == ["SMPL"]
    assert lanes.table().on(CLAUDE) == "SMPL"
    depth_mod.reset_all()


def test_the_level_2_panel_says_where_your_level_2_is():
    from line_lanes import lanes
    from routes.trading_depth_ws import refusal_frame

    lanes._lanes = lanes.table().__class__(you="XLAB")
    frame = refusal_frame("TGHL", {"ok": False, "lane": True,
                                   "error": "Your Level 2 is on XLAB -- open TGHL in front to bring it here."})
    assert frame["evicted"] is True and frame["lane"] == {"you": "XLAB", "claude": None, "brain": None}
    assert "Your Level 2 is on XLAB" in frame["message"]


# -- Claude's limits --------------------------------------------------------------------------------------
ORDER = {"symbol": "SMPL", "qty": 600, "entry": 4.21, "stop": 4.00, "target": 4.60}


@pytest.mark.parametrize(("change", "words"), [
    ({"qty": 1200}, "over Claude's 1,000"),
    ({"stop": 3.90}, "over Claude's $150"),
    ({"stop": 4.25}, "under the entry"),
    ({"stop": None}, "carries a stop"),
    ({"target": 4.10}, "above the entry"),
    ({"qty": 10.5}, "whole number"),
    ({"target2": 4.90}, "first half's shares"),
    ({"trigger": 4.30}, "trigger"),
])
def test_an_entry_outside_claudes_limits_is_refused_in_words(change, words):
    assert words in (rules.shape_refusal({**ORDER, **change}) or "")


def test_an_entry_inside_the_limits_passes():
    assert rules.shape_refusal(ORDER) is None
    assert rules.shape_refusal({**ORDER, "target2": 4.90, "target1_qty": 300, "trigger": 4.15}) is None


def test_the_day_window_and_the_day_stop():
    assert rules.window_refusal(datetime(2026, 10, 7, 6, 59, tzinfo=ET))
    assert rules.window_refusal(datetime(2026, 10, 7, 10, 0, tzinfo=ET)) is None
    assert rules.window_refusal(datetime(2026, 10, 7, 15, 30, tzinfo=ET))
    assert rules.window_refusal(datetime(2026, 10, 10, 10, 0, tzinfo=ET))      # a Saturday
    assert "done for today" in (rules.day_refusal(1, -500.0) or "")
    assert "done for today" in (rules.day_refusal(40, -500.0) or "")
    assert rules.day_refusal(2, -499.0) is None


def test_claude_has_no_daily_trade_count_by_default():
    """Operator, 2026-10-27: "u have infinite trades so we LEARN!" -- a 4th (or 40th) entry passes the day check;
    only the -$500 day stop ends Claude's day."""
    assert rules.AGENT_MAX_ENTRIES_A_DAY is None
    assert rules.day_refusal(3, 0.0) is None
    assert rules.day_refusal(40, -499.0) is None
    assert view.status()["today"]["max_entries"] is None


def test_a_set_trade_count_still_caps_claude(monkeypatch):
    monkeypatch.setattr(rules, "AGENT_MAX_ENTRIES_A_DAY", 3)
    assert rules.day_refusal(2, 0.0) is None
    assert "3 of its 3" in (rules.day_refusal(3, 0.0) or "")


# -- Paper only -------------------------------------------------------------------------------------------
def _cmd(**kw):
    base = dict(operation="place", idempotency_key="k", source="bot", origin="claude", symbol="SMPL", side="BUY",
                qty=1.0, order_type="LMT", limit_price=1.0)
    return ExecutionCommand(**{**base, **kw})


def test_a_claude_send_never_goes_anywhere_but_paper():
    assert venue_door.wrong_venue(_cmd(), "live") and venue_door.wrong_venue(_cmd(), "sim")
    assert venue_door.wrong_venue(_cmd(), "paper") is None
    close = _cmd(source="flatten", side="SELL", order_type="MKT", limit_price=None, target_venue="live")
    assert "Claude trades Paper only" in (venue_door.target_refusal(close) or "")
    assert venue_door.target_refusal(_cmd(source="flatten", side="SELL", order_type="MKT", limit_price=None,
                                          target_venue="paper")) is None


def test_claudes_fills_count_on_claudes_own_line():
    from loss_limit.accounts import by_of

    assert by_of({"order_source": "bot", "order_origin": "claude"}) == "claude"
    assert by_of({"order_source": "flatten", "order_origin": "claude"}) == "claude"


def test_the_account_line_stops_claude_too(monkeypatch):
    """ADR 072 decision 8: the Account line stops everyone, Claude included (ADR 068's exception is gone), and the
    door asks for Claude's own line with Claude's origin."""
    from loss_limit import gate

    asked: list = []

    def held(venue, now=None, *, actor):
        asked.append(actor)
        return {"text": "Daily loss limit reached on Paper"}

    monkeypatch.setattr(gate, "stopped", held)
    assert gate.buy_refusal("BUY", "bot", "paper", origin="claude") is not None
    assert gate.buy_refusal("BUY", "manual", "paper") is not None
    assert gate.buy_refusal("BUY", "bot", "live", origin="claude") is not None
    assert asked == ["claude", "you", "claude"]


def test_claude_never_unlocks_a_padlock_the_operator_locked():
    reset_venue()
    set_venue("paper")
    try:
        _safety.arm(False, actor="operator")
        assert _safety.locked_by() == "operator"
        assert _safety.arm(True, actor="operator") == (None, "")
        assert _safety.locked_by() is None
    finally:
        _safety.arm(False, actor="test")
        _safety._locked_by = None
        reset_venue()


# -- end to end on Paper ----------------------------------------------------------------------------------
class Market:
    def __init__(self) -> None:
        self.px = {"SMPL": [4.20, 4.19, 4.21], "GAPX": [1.90, 1.89, 1.91]}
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


@pytest.fixture
def paper(monkeypatch, short_market_open):
    """The desk on Paper and armed, Claude's line on SMPL, the view lock clear, the clock 10:30 ET."""
    import market
    from market_view import gate

    reset_venue()
    reset_brokers()
    for mod in (service, inflight, telemetry):
        mod.reset_for_tests()
    m = Market()
    monkeypatch.setattr(practice_broker, "LiveReference", lambda: m)
    monkeypatch.setattr("practice.reference.LiveReference", lambda: m)
    set_venue("paper")
    _safety.set_armed(True, reason="test")
    monkeypatch.setattr(ibkr_client, "is_ready", lambda: True)
    from short_sale import whatif

    async def _no_answer(*args, **kwargs):
        return None

    monkeypatch.setattr(whatif, "request", lambda *a, **k: False)
    monkeypatch.setattr(whatif, "ask", _no_answer)
    monkeypatch.setattr(market, "now_et", lambda: datetime.fromtimestamp(m.now, tz=ET))
    monkeypatch.setattr(agent_clock, "now", lambda: m.now)
    monkeypatch.setattr(gate, "desk_lock", lambda symbol, **kw: None)

    from line_lanes import lanes as lane_table
    from line_lanes.table import Lanes

    async def _hold(symbol):
        lane_table._lanes = Lanes(claude=symbol.upper())                # Claude's lane, both lines up
        return None

    import ibkr.depth as depth_mod
    from ibkr import tape_stream

    monkeypatch.setattr(lines, "acquire", _hold)
    monkeypatch.setattr(depth_mod, "is_live", lambda s: s.upper() == lane_table.table().claude)
    monkeypatch.setattr(tape_stream, "is_subscribed", lambda s: s.upper() == lane_table.table().claude)
    monkeypatch.setenv("NOVA_API_KEY", "agent-test-key")
    monkeypatch.setenv("NOVA_API_HOST", "127.0.0.1")
    from main import app
    from traders import switches

    switches.set_switch("claude", True, "test")                     # the operator switched Claude On (ADR 072)
    yield SimpleNamespace(market=m, broker=for_venue("paper"), client=TestClient(app), key=headers("agent-test-key"))
    for mod in (service, inflight, telemetry):
        mod.reset_for_tests()
    reset_brokers()
    reset_venue()


def _seat(p) -> dict:
    got = p.client.post("/api/agent/trader/seat", headers=p.key)
    assert got.status_code == 200, got.text
    h = {**p.key, "X-Agent-Seat": got.json()["token"]}
    watched = p.client.post("/api/agent/trader/watch", headers=h, json={"symbol": "SMPL"})
    assert watched.status_code == 200, watched.text
    return h


def test_a_limit_entry_rests_its_stop_and_target_with_it_on_paper(paper):
    h = _seat(paper)
    got = paper.client.post("/api/agent/trader/order", headers=h, json={
        "kind": "limit", "symbol": "SMPL", "qty": 600, "entry": 4.10, "stop": 3.90, "target": 4.60,
        "why": "FDA clearance, float 3.1M, no offering on file"})
    assert got.status_code == 200, got.text
    rows = ledger.working()
    assert {r["leg_role"] for r in rows} == {"parent", "target", "stop"}
    assert all(r["order_origin"] == "claude" and r["order_source"] == "bot" for r in rows)
    status = got.json()["status"]
    assert status["state"] == SEAT_SET and status["note"]["text"].startswith("FDA")
    assert status["text"] == "Claude · Buy set SMPL 4.10"


def test_an_entry_fills_then_nova_sells_claudes_shares_at_1555(paper):
    h = _seat(paper)
    got = paper.client.post("/api/agent/trader/order", headers=h, json={
        "kind": "limit", "symbol": "SMPL", "qty": 500, "entry": 4.25, "stop": 4.00, "target": 4.80, "why": "go"})
    assert got.status_code == 200, got.text
    assert ledger.position("SMPL") == 500                     # marketable: filled at the ask
    assert view.status()["state"] == SEAT_IN
    paper.market.now = at("15:55:30")
    asyncio.run(watcher.run_pass(now=paper.market.now))
    assert ledger.position("SMPL") == 0 and not ledger.working()


def test_shares_nova_sells_for_claude_leave_claudes_books(paper):
    """Codex review on PR #1239: a loss line's Auto sell closes Claude's shares under its own origin -- since ADR
    072 Claude's own line's (``loss_limit_claude``)."""
    h = _seat(paper)
    got = paper.client.post("/api/agent/trader/order", headers=h, json={
        "kind": "limit", "symbol": "SMPL", "qty": 100, "entry": 4.25, "stop": 4.00, "target": 4.80, "why": "go"})
    assert got.status_code == 200 and ledger.position("SMPL") == 100
    for row in ledger.working():
        asyncio.run(service.execute(ExecutionCommand(
            operation="cancel", idempotency_key=f"ll-cancel-{row['order_id']}", source="cancel_working",
            symbol="SMPL", order_id=int(row["order_id"]), target_venue="paper", origin="loss_limit_claude"),
            wait_ack=False))
    paper.market.px["SMPL"] = [4.30, 4.29, 4.31]
    sold = asyncio.run(service.execute(ExecutionCommand(
        operation="place", idempotency_key="ll-sell", source="flatten", origin="loss_limit_claude", symbol="SMPL",
        side="SELL", qty=100.0, order_type="MKT", outside_rth=True, skip_risk=True, target_venue="paper",
        intent="flatten"), wait_ack=False))
    assert sold.ok, sold.error
    assert paper.broker.ledger.held_qty("SMPL") == 0
    assert ledger.position("SMPL") == 0 and ledger.positions() == {}
    assert ledger.others_in("SMPL") is None                   # no phantom shares blocking the next trade
    assert 6.0 < ledger.day_pnl() < 8.0                       # bought at the 4.21 ask, sold at the 4.29 bid, less fees
    assert asyncio.run(watcher.end_seat("test")) == []        # nothing left to sell


def test_claude_will_not_trade_a_stock_someone_else_holds(paper):
    h = _seat(paper)
    receipt = asyncio.run(service.execute(ExecutionCommand(
        operation="place", idempotency_key="operator-buy", source="manual", symbol="SMPL", side="BUY", qty=100.0,
        order_type="LMT", limit_price=4.25, skip_risk=True), wait_ack=False))
    assert receipt.ok, receipt.error
    got = paper.client.post("/api/agent/trader/order", headers=h, json={
        "kind": "limit", "symbol": "SMPL", "qty": 100, "entry": 4.10, "stop": 4.00, "target": 4.60, "why": "x"})
    assert got.status_code == 409 and got.json()["detail"]["reason"] == "AGENT_NOT_MINE"


def test_the_desk_on_live_refuses_claudes_entry(paper):
    h = _seat(paper)
    set_venue("live")
    got = paper.client.post("/api/agent/trader/order", headers=h, json={
        "kind": "limit", "symbol": "SMPL", "qty": 100, "entry": 4.10, "stop": 4.00, "target": 4.60, "why": "x"})
    assert got.status_code == 409 and got.json()["detail"]["reason"] == "AGENT_NOT_PAPER"


def test_on_live_claude_still_raises_its_own_stop_on_paper(paper):
    """ADR 072 Amendment 3: the desk on Live pauses Claude's entries; its open Paper trade keeps its stop, and the
    stop still moves up -- with the desk disarmed, as a close goes."""
    from ibkr import safety

    h = _seat(paper)
    got = paper.client.post("/api/agent/trader/order", headers=h, json={
        "kind": "limit", "symbol": "SMPL", "qty": 500, "entry": 4.25, "stop": 4.00, "target": 4.80, "why": "go"})
    assert got.status_code == 200 and ledger.position("SMPL") == 500
    stop = next(r for r in ledger.working() if r["leg_role"] == "stop")
    set_venue("live")
    assert safety.armed() is False                         # the venue change disarmed the desk
    up = paper.client.post("/api/agent/trader/stop", headers=h, json={"order_id": stop["order_id"], "stop": 4.10})
    assert up.status_code == 200, up.text
    assert float(next(r for r in ledger.working() if r["leg_role"] == "stop")["stop_price"]) == 4.10
    assert ledger.position("SMPL") == 500                     # nothing was sold, and nothing went to Live


def test_leaving_paper_cancels_claudes_waiting_buy_and_its_status_says_paused(paper):
    """ADR 072 Amendment 4: Claude's buy still waiting on Paper is cancelled when the desk leaves Paper, and its
    status says it is paused while its switch is On."""
    from traders import switches

    h = _seat(paper)
    switches.set_switch("claude", True, "test")
    got = paper.client.post("/api/agent/trader/order", headers=h, json={
        "kind": "limit", "symbol": "SMPL", "qty": 600, "entry": 4.10, "stop": 3.90, "target": 4.60, "why": "go"})
    assert got.status_code == 200 and ledger.working() and ledger.position("SMPL") == 0
    moved = paper.client.post("/api/desk/venue", headers=paper.key, json={"venue": "live"})
    assert moved.status_code == 200, moved.text
    assert [(r["symbol"], r["by"]) for r in moved.json()["left"]] == [("SMPL", "claude")]
    assert ledger.working() == []
    status = paper.client.get("/api/agent/trader").json()
    assert status["paused"]["reason"] == "TRADER_PAUSED" and status["paused"]["venue"] == "live"
    assert [e["kind"] for e in status["events"]][:2] == ["paused", "paused"]
    claude = paper.client.get("/api/traders").json()["traders"]["claude"]
    assert claude["paused"]["venue"] == "live" and claude["text"] == "Claude · Paper only · paused while you're on Live" == status["text"]
    set_venue("paper")
    assert paper.client.get("/api/agent/trader").json()["paused"] is None


def test_a_break_sends_its_bracket_when_a_print_reaches_the_trigger(paper):
    h = _seat(paper)
    got = paper.client.post("/api/agent/trader/order", headers=h, json={
        "kind": "break", "symbol": "SMPL", "qty": 400, "trigger": 4.30, "top": 4.34, "stop": 4.05, "target": 4.80,
        "why": "over the 4.30 seller"})
    assert got.status_code == 200, got.text
    assert not ledger.working() and len(seat.breaks()) == 1
    asyncio.run(watcher.run_pass(now=paper.market.now + 1))
    assert not ledger.working()                              # no print at 4.30 yet
    paper.market.px["SMPL"] = [4.31, 4.30, 4.32]
    paper.market.prints.append((paper.market.now + 2, 4.31))
    asyncio.run(watcher.run_pass(now=paper.market.now + 3))
    assert not seat.breaks()
    assert ledger.position("SMPL") == 400                    # bought up to 4.34, at the 4.32 ask
    assert {r["leg_role"] for r in ledger.working()} == {"target", "stop"}


def test_a_quiet_claude_is_closed_out_and_the_seat_freed(paper):
    h = _seat(paper)
    paper.client.post("/api/agent/trader/order", headers=h, json={
        "kind": "limit", "symbol": "SMPL", "qty": 300, "entry": 4.25, "stop": 4.00, "target": 4.80, "why": "go"})
    assert ledger.position("SMPL") == 300
    asyncio.run(watcher.run_pass(now=float(seat.snapshot()["beat_at"]) + AGENT_LEASE_SEC + 5))
    assert ledger.position("SMPL") == 0 and not ledger.working()
    assert seat.holder() is None and lines.held_symbol() is None


def test_switching_claude_off_hands_its_shares_to_you_and_keeps_its_stop(paper):
    """ADR 072: Off hands Claude's position to you -- its stop keeps resting, it opens and closes nothing more there,
    and your Sell reaches its shares after cancelling its exits (origin takeover)."""
    h = _seat(paper)
    paper.client.post("/api/agent/trader/order", headers=h, json={
        "kind": "limit", "symbol": "SMPL", "qty": 300, "entry": 4.25, "stop": 4.00, "target": 4.80, "why": "go"})
    got = paper.client.put("/api/traders/claude/switch", headers=paper.key, json={"on": False})
    assert got.status_code == 200, got.text
    claude = got.json()["traders"]["claude"]
    assert claude["on"] is False and claude["state"] == "off" and claude["text"] == "Claude · Off · SMPL is yours to close"
    assert claude["handed"][0]["symbol"] == "SMPL" and claude["handed"][0]["qty"] == 300
    assert "stop" in {r["leg_role"] for r in paper.broker.ledger.working_orders()}
    assert ledger.positions() == {}                                  # the guard no longer watches it
    again = paper.client.post("/api/agent/trader/order", headers=h, json={
        "kind": "limit", "symbol": "SMPL", "qty": 100, "entry": 4.10, "stop": 4.00, "target": 4.60, "why": "x"})
    assert again.json()["detail"]["reason"] == "AGENT_SWITCH_OFF"
    events = [e["kind"] for e in view.status()["events"]]
    assert "switch_off" in events and "handed" in events
    mine = [p for p in paper.client.get("/api/ibkr/positions").json() if p["symbol"] == "SMPL"]
    assert mine and mine[0]["qty"] == 300 and mine[0]["handed_qty"] == 300 and mine[0]["handed_from"] == "claude"
    # Your Sell of the handed shares: Claude's resting exits go first (TAKEOVER), the fill is booked on Claude's book.
    sold = paper.broker.place("SMPL", "SELL", 300, "MKT", source="manual")
    assert sold["ok"], sold
    assert not [r for r in paper.broker.ledger.working_orders() if r["symbol"] == "SMPL"]
    cancelled = [r for r in paper.broker.ledger.closed_orders() if r.get("reason_code") == "TAKEOVER"]
    assert {r["leg_role"] for r in cancelled} >= {"stop"}
    from practice.history import ledger_fills

    last = ledger_fills(paper.broker.ledger)[-1]
    assert last["owner"] == "you" and last["closed_by"] == "you"
    assert last["parts"][0]["owner"] == "claude" and last["parts"][0]["closed_by"] == "you"


def test_claude_turns_on_only_off_live_and_only_from_the_operator(paper):
    off = paper.client.put("/api/traders/claude/switch", headers=paper.key, json={"on": False})
    assert off.status_code == 200 and off.json()["traders"]["claude"]["on"] is False
    by_claude = paper.client.put("/api/traders/claude/switch", headers={**paper.key, "X-Agent-Seat": "x"},
                                 json={"on": True})
    assert by_claude.status_code == 409 and by_claude.json()["detail"]["reason"] == "TRADER_OPERATOR_ONLY"
    set_venue("live")
    live = paper.client.put("/api/traders/claude/switch", headers=paper.key, json={"on": True})
    assert live.status_code == 409 and live.json()["detail"]["reason"] == "TRADER_LIVE"
    set_venue("paper")
    on = paper.client.put("/api/traders/claude/switch", headers=paper.key, json={"on": True})
    assert on.status_code == 200 and on.json()["traders"]["claude"]["on"] is True
    assert paper.client.put("/api/traders/nobody/switch", headers=paper.key, json={"on": True}).status_code == 404


def test_the_seat_waits_for_a_line_and_says_why(paper, monkeypatch):
    async def _full(symbol):
        return "All 3 Level 2 lines are in use"

    monkeypatch.setattr(lines, "acquire", _full)
    _seat(paper)
    status = view.status()
    assert status["state"] == SEAT_WAITING and "All 3" in status["text"]
    assert any(e["kind"] == "line_wait" for e in status["events"])


def test_a_done_day_stays_said_while_the_desk_is_off_paper(paper, monkeypatch):
    """Paused never hides "Done for today": going back to Paper would not let Claude trade again."""
    from traders import switches

    _seat(paper)
    switches.set_switch("claude", True, "test")
    monkeypatch.setattr(ledger, "day_pnl", lambda fills=None: -600.0)
    set_venue("live")
    status = paper.client.get("/api/agent/trader").json()
    assert status["state"] == "done" and status["text"].startswith("Claude · Done for today")
    assert status["paused"]["venue"] == "live"
    claude = paper.client.get("/api/traders").json()["traders"]["claude"]
    assert claude["text"].startswith("Claude · Done for today")
