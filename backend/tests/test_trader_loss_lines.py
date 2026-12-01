"""Each AI trader's own loss line, end to end on Paper (ADR 072 decision 8, ``loss-limit.md`` "Four lines"):
the count per book from the real ledger, the door's refusals, a line's Auto sell through the real execution door,
and the line as the trader's day stop on its pill, its switch and its own door.
"""
from __future__ import annotations

import pytest

from loss_limit import accounts, gate, settings, state
from tests import traders_paper as desk
from tests.traders_paper import brain_door, buy, claude_seat, send, trip_now, watch_twice


@pytest.fixture
def paper(monkeypatch, short_market_open):
    with desk.desk(monkeypatch) as p:
        yield p


def _owner_qty(p, symbol: str, owner: str) -> float:
    return p.broker.ledger.owners.qty_of(symbol, owner)


def _open_three(p) -> None:
    """Claude holds 500 SMPL, the brain 1,000 GAPX and you 100 MINE, each bought at the ask."""
    assert buy("SMPL", 500, 4.25, origin="claude").ok
    assert buy("GAPX", 1000, 1.95, origin="brain").ok
    assert buy("MINE", 100, 10.05).ok


# -- the count ------------------------------------------------------------------------------------------------
def test_each_traders_fills_count_on_its_own_line(paper):
    _open_three(paper)
    paper.market.mark("SMPL", 4.01)                  # Claude: 500 x -0.20
    paper.market.mark("GAPX", 1.81)                  # the brain: 1,000 x -0.10
    paper.market.mark("MINE", 10.51)                 # you: 100 x +0.50
    got = accounts.read("paper", paper.market.now)
    assert got.unknown is None
    assert got.pnl_of("claude") == pytest.approx(-100.0, abs=3.0)
    assert got.pnl_of("brain") == pytest.approx(-100.0, abs=6.0)
    assert got.pnl_of("you") == pytest.approx(50.0, abs=1.5)
    assert got.pnl == pytest.approx(sum(got.sides.values()), abs=0.011) and got.sides["earlier_bots"] == 0.0
    assert got.opened_today("claude") == [{"symbol": "SMPL", "pnl": got.pnl_of("claude"), "shares": 500.0}]
    assert [s["symbol"] for s in got.opened_today("brain")] == ["GAPX"]
    assert [s["symbol"] for s in got.opened_today("you")] == ["MINE"]
    assert [s["symbol"] for s in got.opened_today()] == ["GAPX", "MINE", "SMPL"]


# -- the door -------------------------------------------------------------------------------------------------
def test_a_traders_tripped_line_refuses_only_that_traders_entry_at_the_door(paper):
    trip_now("claude", loss=510.0, limit=500)
    claude = buy("SMPL", 100, 4.25, origin="claude")
    assert claude.ok is False and claude.reason_code == "LOSS_LIMIT_NO_NEW_BUYS"
    assert claude.error.startswith("Claude's daily loss limit reached on Paper") and "done for today" in claude.error
    assert buy("GAPX", 100, 1.95, origin="brain").ok              # the brain still trades
    assert buy("MINE", 10, 10.05).ok                              # and so do you
    assert paper.broker.ledger.held_qty("SMPL") == 0


def test_the_account_line_refuses_claudes_and_the_brains_entries_at_the_door(paper):
    """ADR 068's exception is gone: the Account line stops everyone."""
    trip_now("account", loss=2040.0, limit=2000)
    for symbol, origin in (("SMPL", "claude"), ("GAPX", "brain"), ("MINE", None)):
        got = buy(symbol, 10, 99.0, origin=origin)
        assert got.ok is False and got.reason_code == "LOSS_LIMIT_NO_NEW_BUYS", (origin, got.error)
        assert got.error.startswith("Daily loss limit reached on Paper")


def test_a_tripped_trader_still_closes_and_its_exits_still_fill(paper):
    assert buy("SMPL", 500, 4.25, origin="claude").ok
    trip_now("claude", loss=510.0, limit=500)
    sold = send(source="flatten", origin="claude", symbol="SMPL", side="SELL", qty=500.0, order_type="MKT",
                target_venue="paper")
    assert sold.ok, sold.error
    assert _owner_qty(paper, "SMPL", "claude") == 0


def test_unchecking_no_new_buys_lifts_your_lines_but_never_a_traders_day_stop(paper):
    settings.update({"no_new_buys": False})
    trip_now("account", loss=2040.0, limit=2000)
    trip_now("brain", loss=510.0, limit=500)
    assert buy("MINE", 10, 10.05).ok                              # the checkbox is yours
    assert buy("SMPL", 10, 4.25, origin="claude").ok              # and the Account line holds nobody now
    brain = buy("GAPX", 10, 1.95, origin="brain")
    assert brain.ok is False and brain.error.startswith("The brain's daily loss limit reached on Paper")


# -- Auto sell ------------------------------------------------------------------------------------------------
def test_claudes_lines_auto_sell_sells_only_claudes_shares_through_the_door(paper):
    h = claude_seat(paper)
    placed = paper.client.post("/api/agent/trader/order", headers=h, json={
        "kind": "limit", "symbol": "SMPL", "qty": 500, "entry": 4.25, "stop": 4.00, "target": 4.80, "why": "go"})
    assert placed.status_code == 200, placed.text
    assert buy("GAPX", 1000, 1.95, origin="brain").ok and buy("MINE", 100, 10.05).ok
    settings.update({"claude_usd": 50, "auto_sell": True})
    paper.market.mark("SMPL", 4.05)                               # Claude is about $80 down: past its $50 line
    watch_twice()
    row = state.record("paper", line="claude")
    assert row["tripped_at"] and row["limit_usd"] == 50 and row["sell"] == "done" and row["sell_error"] is None
    assert [(c["symbol"], c["side"], c["qty"], c["ok"]) for c in row["sold"]] == [("SMPL", "SELL", 500.0, True)]
    ledger = paper.broker.ledger
    assert _owner_qty(paper, "SMPL", "claude") == 0 and ledger.held_qty("SMPL") == 0
    assert _owner_qty(paper, "GAPX", "brain") == 1000 and _owner_qty(paper, "MINE", "you") == 100     # left alone
    assert not [r for r in ledger.working_orders() if r["symbol"] == "SMPL"]         # its stop and target went first
    close = next(r for r in ledger.closed_orders() if r.get("order_origin") == "loss_limit_claude"
                 and r.get("status") == "Filled")
    assert (close["order_source"], close["side"], float(close["filled_qty"])) == ("flatten", "SELL", 500.0)
    assert accounts.by_of(close) == "claude"                      # booked on Claude's own book and line
    from practice.history import ledger_fills

    assert ledger_fills(ledger)[-1]["owner"] == "claude"
    # The other lines saw nothing of it.
    assert not state.record("paper", line="brain").get("tripped_at") and not state.record("paper").get("tripped_at")


def test_a_traders_line_sells_a_position_it_handed_to_you(paper):
    """Its trade stays on its record and its line (decision 6), so its line's Auto sell still closes it."""
    assert buy("GAPX", 1000, 1.95, origin="brain").ok
    off = paper.client.put("/api/traders/brain/switch", headers=paper.key, json={"on": False})
    assert off.status_code == 200 and off.json()["traders"]["brain"]["handed"][0]["symbol"] == "GAPX"
    settings.update({"brain_usd": 50, "auto_sell": True})
    paper.market.mark("GAPX", 1.80)                               # the brain's record is about $110 down
    watch_twice()
    row = state.record("paper", line="brain")
    assert row["sell"] == "done" and row["sold"][0]["ok"] is True, row
    assert _owner_qty(paper, "GAPX", "brain") == 0
    from practice.history import ledger_fills

    last = ledger_fills(paper.broker.ledger)[-1]
    assert last["owner"] == "brain" and not last.get("closed_by")      # Nova's line closed it, not you


def test_the_traders_own_order_still_may_not_touch_a_stock_it_handed_to_you(paper):
    """Only its loss line reaches handed shares: the trader's own close there is still refused."""
    assert buy("GAPX", 1000, 1.95, origin="brain").ok
    paper.client.put("/api/traders/brain/switch", headers=paper.key, json={"on": False})
    got = send(source="flatten", origin="brain", symbol="GAPX", side="SELL", qty=1000.0, order_type="MKT",
               target_venue="paper")
    assert got.ok is False and got.reason_code == "OWNERS_TRADERS_STOCK"
    assert _owner_qty(paper, "GAPX", "brain") == 1000


def test_your_line_still_sells_only_your_shares(paper):
    """Nothing changes for your own trading: the You line counts and sells yours, and leaves the traders' alone."""
    _open_three(paper)
    settings.update({"you_usd": 20, "auto_sell": True})
    paper.market.mark("MINE", 9.60)                               # you are about $40 down
    watch_twice()
    row = state.record("paper", line="you")
    assert row["tripped_at"] and [(c["symbol"], c["ok"]) for c in row["sold"]] == [("MINE", True)]
    assert _owner_qty(paper, "MINE", "you") == 0
    assert _owner_qty(paper, "SMPL", "claude") == 500 and _owner_qty(paper, "GAPX", "brain") == 1000
    close = next(r for r in paper.broker.ledger.closed_orders() if r.get("order_origin") == "loss_limit_you")
    assert accounts.by_of(close) == "you"
    stop = gate.stopped("paper", actor="you")
    assert stop["line"] == "you" and gate.stopped("paper", actor="claude") is None


def test_the_account_lines_auto_sell_still_sells_everyone(paper):
    _open_three(paper)
    settings.update({"limit_usd": 50, "claude_usd": None, "brain_usd": None, "auto_sell": True})
    paper.market.mark("SMPL", 4.05)
    paper.market.mark("GAPX", 1.85)
    watch_twice()
    row = state.record("paper")
    assert row["sell"] == "done" and {c["symbol"] for c in row["sold"]} == {"SMPL", "GAPX", "MINE"}
    assert all(c["ok"] for c in row["sold"])
    for symbol in ("SMPL", "GAPX", "MINE"):
        assert paper.broker.ledger.held_qty(symbol) == 0


# -- the line is the trader's day stop ------------------------------------------------------------------------
def test_a_tripped_line_reads_done_for_today_on_the_pill_and_on_is_refused(paper):
    trip_now("claude", loss=512.0, limit=500)
    traders = paper.client.get("/api/traders").json()["traders"]
    claude, brain = traders["claude"], traders["brain"]
    assert claude["done_for_today"] is True and claude["can_turn_on"] is False
    assert claude["why_not_on"]["reason"] == "TRADER_DAY_STOP"
    assert "its daily loss limit ($500) was reached" in claude["why_not_on"]["error"]
    assert claude["today"]["loss_limit_usd"] == -500.0 and claude["today"]["tripped_at"] > 0
    assert brain["done_for_today"] is False and brain["today"] == {"pnl": 0.0, "loss_limit_usd": -500.0,
                                                                    "tripped_at": None}
    paper.client.put("/api/traders/claude/switch", headers=paper.key, json={"on": False})
    off = paper.client.get("/api/traders").json()["traders"]["claude"]
    assert off["state"] == "done" and off["text"].startswith("Claude · Done for today")
    again = paper.client.put("/api/traders/claude/switch", headers=paper.key, json={"on": True})
    assert again.status_code == 409 and again.json()["detail"]["reason"] == "TRADER_DAY_STOP"


def test_claudes_seat_refuses_an_entry_once_its_line_tripped(paper):
    h = claude_seat(paper)
    trip_now("claude", loss=512.0, limit=500)
    got = paper.client.post("/api/agent/trader/order", headers=h, json={
        "kind": "limit", "symbol": "SMPL", "qty": 100, "entry": 4.10, "stop": 4.00, "target": 4.60, "why": "x"})
    assert got.status_code == 409 and got.json()["detail"]["reason"] == "AGENT_LIMIT"
    assert "done for today" in got.json()["detail"]["error"]
    status = paper.client.get("/api/agent/trader").json()
    assert status["state"] == "done" and status["today"]["day_stop"] == -500.0


def test_the_brains_door_reads_its_line_as_its_day_stop(paper):
    h = brain_door(paper)
    before = paper.client.get("/api/brain", headers=h).json()
    assert before["can_enter"] is True and before["today"] == {"pnl": 0.0, "loss_limit_usd": -500.0,
                                                                "tripped_at": None}
    settings.update({"brain_usd": 2500})
    assert paper.client.get("/api/brain", headers=h).json()["today"]["loss_limit_usd"] == -2500.0
    trip_now("brain", loss=2510.0, limit=2500)
    status = paper.client.get("/api/brain", headers=h).json()
    assert status["can_enter"] is False and status["why_not"]["code"] == "BRAIN_DAY_STOP"
    assert status["today"]["tripped_at"] > 0
    # The shape its program reads is unchanged.
    assert {"limits", "today", "can_enter", "why_not", "position", "orders", "handed", "switch", "session",
            "venue"} <= set(status)
    assert set(status["limits"]) == {"max_shares", "risk_usd", "budget_usd", "budget_used_usd", "flat_by"}
    order = paper.client.post("/api/brain/order", headers=h, json={
        "symbol": "GAPX", "qty": 100, "limit": 1.95, "stop": 1.80, "target": 2.50, "why": "x"})
    assert order.status_code == 409 and order.json()["detail"]["reason"] == "BRAIN_DAY_STOP"


def test_a_trader_at_its_line_is_refused_at_once_without_waiting_out_the_ten_seconds(paper, monkeypatch):
    """The code's day stop was instant; the line is too: an entry is refused in the second its day reaches it."""
    from brain import book

    h = brain_door(paper)
    settings.update({"brain_usd": 300})
    monkeypatch.setattr(book, "day_pnl", lambda: -300.0)
    order = paper.client.post("/api/brain/order", headers=h, json={
        "symbol": "GAPX", "qty": 100, "limit": 1.95, "stop": 1.80, "target": 2.50, "why": "x"})
    assert order.status_code == 409 and order.json()["detail"]["reason"] == "BRAIN_DAY_STOP"
    assert "reached its $-300 day stop" in order.json()["detail"]["error"]
    assert not state.record("paper", line="brain").get("tripped_at")            # the watcher has not tripped it yet
    monkeypatch.setattr(book, "day_pnl", lambda: -299.0)
    assert paper.client.get("/api/brain", headers=h).json()["can_enter"] is True


def test_a_trader_with_no_line_has_no_day_stop(paper, monkeypatch):
    from brain import book

    h = brain_door(paper)
    settings.update({"brain_usd": None})
    monkeypatch.setattr(book, "day_pnl", lambda: -9_999.0)
    status = paper.client.get("/api/brain", headers=h).json()
    assert status["can_enter"] is True and status["today"]["loss_limit_usd"] is None
    assert paper.client.get("/api/traders").json()["traders"]["brain"]["done_for_today"] is False


def test_raising_a_traders_line_lets_it_trade_again(paper):
    trip_now("claude", loss=512.0, limit=500)
    assert buy("SMPL", 100, 4.25, origin="claude").ok is False
    saved = paper.client.put("/api/loss-limit", headers=paper.key, json={"claude_usd": 1500})
    assert saved.status_code == 200 and saved.json()["settings"]["claude_usd"] == 1500
    assert saved.json()["accounts"]["paper"]["lines"]["claude"]["tripped_at"] is None    # the change cleared it
    assert buy("SMPL", 100, 4.25, origin="claude").ok
    assert paper.client.get("/api/traders").json()["traders"]["claude"]["today"]["loss_limit_usd"] == -1500.0


def test_a_done_day_says_so_on_live_too(paper):
    from sim.mode import set_venue

    trip_now("brain", loss=512.0, limit=500)
    set_venue("live")
    brain = paper.client.get("/api/traders").json()["traders"]["brain"]
    assert brain["why_not_on"]["reason"] == "TRADER_LIVE" and brain["done_for_today"] is True
