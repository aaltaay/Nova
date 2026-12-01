"""The daily loss limit's four lines (ADR 072 decision 8): the split count, each line's trip, and the migration."""
from __future__ import annotations

import asyncio
import json

import pytest

from loss_limit import gate, settings, state, watch
from loss_limit.accounts import by_of, holder_of
from loss_limit.count import Count, Fill, Held, count

NOW = 1_792_071_138.0          # 2026-10-15 09:32:18 ET
BOOKS = ("you", "claude", "brain", "earlier_bots")


@pytest.fixture(autouse=True)
def _fresh():
    settings.reset_for_tests()
    state.reset_for_tests()
    watch.reset_for_tests()
    yield
    settings.reset_for_tests()
    state.reset_for_tests()
    watch.reset_for_tests()


def _by(got: Count, symbol: str, side: str) -> dict:
    return next(s for s in got.stocks if s["symbol"] == symbol)["by"][side]


# -- whose fill: the order's own stamps ------------------------------------------------------------
def test_whose_order_reads_the_rows_own_source_bot_id_and_origin():
    assert by_of({"order_source": "manual"}) == "you"
    assert by_of({"order_source": "manual", "order_origin": "approve"}) == "you"       # you approved it
    assert by_of({"order_source": "manual", "order_origin": "nova_exit"}) == "you"     # your shares' exit
    assert by_of({"order_source": "flatten", "order_origin": "ticket_flatten"}) == "you"
    assert by_of({"order_source": "flatten", "order_origin": "loss_limit_you"}) == "you"
    assert by_of({"order_source": "bot", "order_origin": "claude"}) == "claude"
    assert by_of({"order_source": "flatten", "order_origin": "claude"}) == "claude"    # Claude's own close
    assert by_of({"order_source": "flatten", "order_origin": "loss_limit_claude"}) == "claude"
    assert by_of({"order_source": "bot", "order_origin": "brain"}) == "brain"
    assert by_of({"order_source": "flatten", "order_origin": "loss_limit_brain"}) == "brain"
    # The retired bots are Earlier bots: a book, with no line of its own.
    assert by_of({"order_source": "bot", "order_origin": "auto_entry"}) == "earlier_bots"
    assert by_of({"order_source": "manual", "bot_id": "fp-1"}) == "earlier_bots"
    assert by_of({"order_source": "flatten", "order_origin": "live_trader"}) == "earlier_bots"
    assert by_of({"order_source": "flatten", "order_origin": "loss_limit_bots"}) == "earlier_bots"   # an old row
    for nova in ("loss_limit", "day_cover", "margin_call", None):
        assert by_of({"order_source": "flatten", "order_origin": nova}) is None
    assert by_of({"order_source": "kill", "order_origin": "emergency_kill"}) is None
    # The count is handed the holder itself, so a retired bot's own close takes its own shares first.
    assert holder_of({"order_source": "flatten", "order_origin": "live_trader"}) == "live_trader"
    assert holder_of({"order_source": "bot", "order_origin": "brain"}) == "brain"


def test_the_lines_are_the_three_traders_and_the_books_add_earlier_bots():
    from constants_loss_limit import LOSS_LIMIT_BOOKS, LOSS_LIMIT_LINES, LOSS_LIMIT_SIDES, LOSS_LIMIT_SIDE_ORIGINS
    from constants_owners import BOOKS as OWNER_BOOKS
    from constants_owners import OWNERS, TRADER_LOSS_ORIGINS

    assert LOSS_LIMIT_LINES == ("account", "you", "claude", "brain") and LOSS_LIMIT_SIDES == OWNERS
    assert LOSS_LIMIT_BOOKS == OWNER_BOOKS == BOOKS
    assert {LOSS_LIMIT_SIDE_ORIGINS[t]: t for t in ("claude", "brain")} == TRADER_LOSS_ORIGINS


# -- the split count --------------------------------------------------------------------------------
def test_each_book_counts_its_own_stocks_and_they_add_up_to_the_account():
    fills = [Fill("A", 100, 10.0, 1.0, "you", 1), Fill("A", -100, 9.0, 1.0, "you", 2),     # yours: -100 - 2
             Fill("B", 200, 5.0, 1.0, "claude", 3),                                       # Claude's: open
             Fill("C", 100, 2.0, 1.0, "brain", 4), Fill("C", -100, 2.5, 1.0, "brain", 5),  # the brain's: +50 - 2
             Fill("D", 10, 1.0, 0.0, "live_trader", 6), Fill("D", -10, 0.5, 0.0, "live_trader", 7)]  # a retired bot's
    got = count(fills, {"B": Held(200, 4.5)})                                             # Claude: -100 - 1
    assert got.pnl_of("you") == -102.0 and got.pnl_of("claude") == -101.0 and got.pnl_of("brain") == 48.0
    assert got.sides == {"you": -102.0, "claude": -101.0, "brain": 48.0, "earlier_bots": -5.0}
    assert got.pnl == -160.0 == round(sum(got.sides.values()), 2)
    assert got.loss_of("claude") == 101.0 and got.loss_of("brain") == 0.0 and got.loss_of("account") == 160.0
    assert got.opened_today("claude") == [{"symbol": "B", "pnl": -101.0, "shares": 200.0}]
    assert got.opened_today("you") == [] and got.opened_today("brain") == []
    assert set(_by(got, "B", "claude")) == {"pnl", "shares"}
    assert all(set(stock["by"]) == set(BOOKS) for stock in got.stocks)


def test_a_traders_close_takes_its_own_shares_first_when_you_hold_the_same_stock():
    """History from before ADR 072, when two could hold one stock: the rule still splits it."""
    fills = [Fill("X", 100, 2.0, 0.0, "claude", 1), Fill("X", 200, 2.1, 0.0, "you", 2),
             Fill("X", -100, 2.5, 0.0, "claude", 3)]                                      # Claude's stop / target
    got = count(fills, {"X": Held(200, 2.0)})
    assert _by(got, "X", "claude") == {"pnl": 50.0, "shares": 0.0}                        # +0.50 on 100
    assert _by(got, "X", "you") == {"pnl": -20.0, "shares": 200.0}                        # 200 at 2.10, now 2.00
    assert got.opened_today("you") == [{"symbol": "X", "pnl": -20.0, "shares": 200.0}]
    assert got.opened_today("claude") == []


def test_whoever_opened_it_owns_the_trade_your_close_of_a_handed_position_counts_on_the_trader():
    fills = [Fill("Y", 300, 4.0, 1.5, "brain", 1),
             Fill("Y", -300, 3.0, 1.5, "you", 2)]       # you sold the brain's handed shares: you held none
    got = count(fills, {})
    assert got.pnl_of("brain") == -303.0 and got.pnl_of("you") == 0.0                     # the close's cost too


def test_novas_own_close_takes_from_each_side_in_proportion():
    fills = [Fill("Z", 100, 1.0, 0.0, "you", 1), Fill("Z", 300, 1.0, 0.0, "claude", 2),
             Fill("Z", -200, 0.5, 4.0, None, 3)]                                          # KILL, half of it
    got = count(fills, {"Z": Held(200, 0.5)})
    assert _by(got, "Z", "you")["shares"] == 50.0 and _by(got, "Z", "claude")["shares"] == 150.0
    assert got.pnl_of("you") == -51.0 and got.pnl_of("claude") == -153.0                  # each 1/4, 3/4 of $4
    assert got.pnl == got.pnl_of("you") + got.pnl_of("claude")


def test_a_traders_lines_auto_sell_gives_the_sold_shares_back_to_that_trader():
    fills = [Fill("W", 100, 3.0, 0.0, "you", 1), Fill("W", 100, 3.0, 0.0, "brain", 2),
             Fill("W", -100, 2.0, 0.0, "brain", 3)]     # the brain's line's Auto sell (origin loss_limit_brain)
    got = count(fills, {"W": Held(100, 2.0)})
    assert _by(got, "W", "brain") == {"pnl": -100.0, "shares": 0.0}
    assert _by(got, "W", "you") == {"pnl": -100.0, "shares": 100.0}


def test_an_old_bots_line_close_still_splits_as_it_did():
    """A ``loss_limit_bots`` row from before the upgrade closes every holder but you, in proportion."""
    fills = [Fill("V", 100, 1.0, 0.0, "you", 1), Fill("V", 100, 1.0, 0.0, "claude", 2),
             Fill("V", 300, 1.0, 0.0, "live_trader", 3), Fill("V", -200, 0.5, 0.0, "bots", 4)]
    got = count(fills, {"V": Held(300, 0.5)})
    assert _by(got, "V", "you")["shares"] == 100.0                                        # yours were left alone
    assert _by(got, "V", "claude")["shares"] == 50.0 and _by(got, "V", "earlier_bots")["shares"] == 150.0


def test_shorts_split_the_same_way_and_held_before_still_never_counts():
    fills = [Fill("S", -100, 5.0, 0.0, "claude", 1), Fill("S", 100, 5.2, 0.0, None, 2),    # the day cover
             Fill("OLD", 10, 1.0, 0.0, "claude", 3)]
    got = count(fills, {"OLD": Held(110, 1.0)})
    assert got.pnl_of("claude") == -20.0 and got.pnl_of("you") == 0.0 and got.held_before == ["OLD"]


def test_an_unknown_mark_makes_every_line_unknown():
    got = count([Fill("Q", 10, 1.0, 0.0, "brain", 1)], {"Q": Held(10, None)})
    assert got.pnl_of("brain") is None and got.loss_of("you") is None and got.loss is None


def test_the_books_add_up_to_the_account_to_the_cent():
    """PR #1130 review: rounding each figure alone gave You -0.01 + Bots -0.01 beside an Account -0.03."""
    fills = [Fill("C", 1, 1.0, 0.0149, "you", 1), Fill("C", 1, 1.0, 0.0149, "claude", 2),
             Fill("D", 100, 1.0001, 0.005, "you", 3), Fill("D", 200, 1.0003, 0.005, "brain", 4),
             Fill("D", -300, 0.99995, 0.01, None, 5)]
    got = count(fills, {"C": Held(2, 1.0)})
    assert _by(got, "C", "you")["pnl"] == -0.01 and _by(got, "C", "claude")["pnl"] == -0.02  # C is -0.03
    assert _by(got, "C", "brain") == {"pnl": 0.0, "shares": 0.0}       # a book that did not trade it reads 0
    assert round(sum(got.sides.values()), 2) == got.pnl
    for stock in got.stocks:
        assert round(sum(stock["by"][book]["pnl"] for book in BOOKS), 2) == stock["pnl"]


def test_your_own_count_is_what_it_was_before_the_books():
    """Nothing changes for your own trading: a day of only your fills counts to the same cent on the Account and
    You lines, whatever the other books hold."""
    fills = [Fill("WETO", 5000, 1.45, 25.015), Fill("WETO", 5000, 1.45, 25.015)]
    got = count(fills, {"WETO": Held(10_000, 1.4099)})
    assert got.pnl == pytest.approx(-451.03, abs=0.01) and got.pnl_of("you") == got.pnl
    assert got.opened_today("you") == got.opened_today()
    assert got.pnl_of("claude") == 0.0 and got.pnl_of("brain") == 0.0


# -- each line's trip ---------------------------------------------------------------------------------
def _run(account: str, at: float, *, you: float = 0.0, claude: float = 0.0, brain: float = 0.0,
         earlier: float = 0.0, stocks=None):
    got = Count(pnl=round(you + claude + brain + earlier, 2), stocks=stocks or [],
                sides={"you": you, "claude": claude, "brain": brain, "earlier_bots": earlier})
    asyncio.run(watch.check(account, got, at))


def _held(at: float) -> tuple[bool, bool, bool]:
    return tuple(gate.buys_stopped("paper", at, actor=actor) for actor in ("you", "claude", "brain"))


def test_claudes_line_stops_only_claude_and_the_account_line_stays_quiet():
    settings.update({"limit_usd": 2000, "you_usd": 300})                 # Claude's line is $500 by default
    for t in (0, 10):
        _run("paper", NOW + t, you=-50.0, claude=-510.0)
    assert state.record("paper", NOW + 10, line="claude")["tripped_at"] == NOW + 10
    assert state.record("paper", NOW + 10, line="claude")["limit_usd"] == 500
    assert not state.record("paper", NOW + 10).get("tripped_at")               # the account is $560 down
    assert _held(NOW + 10) == (False, True, False)                              # you and the brain still buy
    stop = gate.stopped("paper", NOW + 10, actor="claude")
    assert stop["line"] == "claude" and stop["text"].startswith("Claude's daily loss limit reached on Paper")
    assert "$510" in stop["text"] and "$500" in stop["text"]
    assert "Claude is done for today" in stop["text"] and "your own buys still work" in stop["text"]


def test_the_brains_line_stops_only_the_brain_and_says_so_in_its_own_words():
    for t in (0, 10):
        _run("paper", NOW + t, brain=-600.0, claude=-100.0)
    assert _held(NOW + 10) == (False, False, True)
    text = gate.stopped("paper", NOW + 10, actor="brain")["text"]
    assert text.startswith("The brain's daily loss limit reached on Paper")
    assert "the brain is done for today" in text and "raise the brain's limit" in text


def test_your_line_stops_only_you_and_its_warning_comes_first():
    settings.update({"you_usd": 300})
    for t in (0, 10):
        _run("paper", NOW + t, you=-250.0)
    you = state.record("paper", NOW + 10, line="you")
    assert you["warned_at"] == NOW + 10 and you["warned_loss"] == 250.0 and not you.get("tripped_at")
    for t in (20, 30):
        _run("paper", NOW + t, you=-310.0, claude=+900.0)       # Claude's gain never hides your loss
    assert state.record("paper", NOW + 30, line="you")["tripped_at"] == NOW + 30
    assert _held(NOW + 30) == (True, False, False)
    text = gate.stopped("paper", NOW + 30, actor="you")["text"]
    assert text.startswith("Your trades' daily loss limit reached on Paper")
    assert "Claude and the brain still trade" in text


def test_the_door_reads_the_trader_from_the_orders_own_origin():
    """The door asks with no clock: today's record, written now."""
    settings.update({"you_usd": 300})
    state.write("paper", {"tripped_at": NOW, "tripped_loss": 510.0, "limit_usd": 500}, line="claude")
    assert gate.actor_of("bot", "claude") == "claude" and gate.actor_of("bot", "brain") == "brain"
    assert gate.actor_of("manual", None) == "you" and gate.actor_of("manual", "approve") == "you"
    assert gate.buy_refusal("BUY", "bot", "paper", origin="claude")["code"] == "LOSS_LIMIT_NO_NEW_BUYS"
    assert gate.buy_refusal("BUY", "bot", "paper", origin="brain") is None             # the brain still trades
    assert gate.buy_refusal("BUY", "manual", "paper") is None                          # you still buy
    assert gate.buy_refusal("SELL", "flatten", "paper", origin="claude") is None       # Claude's own close
    assert gate.buy_refusal("SELL", "bot", "paper", origin="claude") is None           # its exit
    state.clear()
    state.write("paper", {"tripped_at": NOW, "tripped_loss": 310.0, "limit_usd": 300}, line="you")
    assert gate.buy_refusal("BUY", "manual", "paper") is not None
    assert gate.buy_refusal("BUY", "bot", "paper", origin="claude") is None            # Claude still trades


def test_the_account_line_stops_everyone_claude_and_the_brain_included():
    settings.update({"limit_usd": 500, "you_usd": 400, "claude_usd": 400, "brain_usd": 400})
    for t in (0, 10):
        _run("paper", NOW + t, you=-260.0, claude=-130.0, brain=-130.0)     # nobody at their own line
    assert _held(NOW + 10) == (True, True, True)
    assert gate.stopped("paper", NOW + 10, actor="brain")["line"] == "account"
    assert gate.stopped("paper", NOW + 10, actor="claude")["text"].startswith("Daily loss limit reached on Paper")


def test_the_door_refuses_claudes_and_the_brains_entry_after_the_account_line():
    """ADR 068's exception is gone: the Account line refuses Claude's buy on Paper too. The door asks with no
    clock, so the trip is written now."""
    state.write("paper", {"tripped_at": NOW, "tripped_loss": 2040.0, "limit_usd": 2000})
    for origin in ("claude", "brain"):
        held = gate.buy_refusal("BUY", "bot", "paper", origin=origin)
        assert held["code"] == "LOSS_LIMIT_NO_NEW_BUYS" and held["text"].startswith("Daily loss limit reached on Paper")
    assert gate.buy_refusal("BUY", "manual", "paper") is not None


def test_a_traders_tripped_line_is_its_day_stop_whatever_no_new_buys_says():
    """The checkbox is yours: unchecked, your own lines refuse nothing, and a trader's day stop still holds."""
    settings.update({"limit_usd": 300, "you_usd": 200, "no_new_buys": False})
    for t in (0, 10):
        _run("paper", NOW + t, you=-250.0, claude=-510.0)
    assert state.record("paper", NOW + 10)["tripped_at"] and state.record("paper", NOW + 10, line="you")["tripped_at"]
    assert _held(NOW + 10) == (False, True, False)
    assert gate.line_stop("paper", "account", NOW + 10) is None and gate.line_trip("paper", "account", NOW + 10)
    assert gate.trader_trip("claude", NOW + 10)["loss"] == 510.0 and gate.trader_trip("brain", NOW + 10) is None
    assert gate.trader_trip("you", NOW + 10) is None                            # you have no day stop of this kind


def test_a_line_that_is_off_never_acts():
    settings.update({"limit_usd": 5000, "claude_usd": None, "brain_usd": None})
    for t in (0, 10):
        _run("paper", NOW + t, you=-3000.0, claude=-900.0, brain=-900.0)
    _day, records, _err = state.records(NOW + 10)
    assert set(records.get("paper", {})) == {"account"}                          # only the 80% warning
    assert _held(NOW + 10) == (False, False, False)
    assert settings.lines_on(settings.current()) == ["account"]


def test_earlier_bots_fills_count_on_the_account_line_only():
    settings.update({"limit_usd": 400})
    for t in (0, 10):
        _run("paper", NOW + t, earlier=-450.0)
    _day, records, _err = state.records(NOW + 10)
    assert set(records["paper"]) == {"account"} and records["paper"]["account"]["tripped_loss"] == 450.0


def test_claudes_lines_auto_sell_sells_only_claudes_shares(monkeypatch):
    sold: list = []

    async def fake_sell(account, stocks, on_close=None, *, line="account"):
        sold.append((account, line, stocks))
        return []

    monkeypatch.setattr("loss_limit.sell.sell_opened_today", fake_sell)
    settings.update({"auto_sell": True})
    stocks = [{"symbol": "X", "pnl": -560.0, "shares": 300.0, "by": {
        "you": {"pnl": -40.0, "shares": 200.0}, "claude": {"pnl": -520.0, "shares": 100.0},
        "brain": {"pnl": 0.0, "shares": 0.0}, "earlier_bots": {"pnl": 0.0, "shares": 0.0}}}]
    for t in (0, 10):
        _run("paper", NOW + t, you=-40.0, claude=-520.0, stocks=stocks)
    assert sold == [("paper", "claude", [{"symbol": "X", "pnl": -520.0, "shares": 100.0}])]
    assert state.record("paper", NOW + 10, line="claude")["sell"] == "done"


def test_two_lines_tripping_in_one_pass_sell_one_at_a_time_from_a_fresh_count(monkeypatch):
    sold: list = []

    async def fake_sell(account, stocks, on_close=None, *, line="account"):
        sold.append((line, [s["shares"] for s in stocks]))
        return []

    monkeypatch.setattr("loss_limit.sell.sell_opened_today", fake_sell)
    settings.update({"limit_usd": 500, "brain_usd": 400, "auto_sell": True})
    stocks = [{"symbol": "X", "pnl": -600.0, "shares": 300.0, "by": {
        "you": {"pnl": -150.0, "shares": 200.0}, "brain": {"pnl": -450.0, "shares": 100.0}}}]
    for t in (0, 10):
        _run("paper", NOW + t, you=-150.0, brain=-450.0, stocks=stocks)
    assert sold == [("account", [300.0])]                                       # the Account line sold first
    assert state.record("paper", NOW + 10, line="brain")["sell"] == "pending"
    _run("paper", NOW + 11, you=-150.0, brain=-450.0)                           # next pass: nothing left
    assert sold[-1] == ("brain", []) and state.record("paper", NOW + 11, line="brain")["sell"] == "done"


def test_a_traders_line_never_sells_on_live():
    """Every Live fill is yours, so the count never lists a trader's shares there; if it ever did, nothing is sent."""
    from loss_limit import sell

    got = asyncio.run(sell.sell_opened_today("live", [{"symbol": "A", "pnl": -1.0, "shares": 10.0}], line="brain"))
    assert got == []
    assert sell.origin_of("claude") == "loss_limit_claude" and sell.origin_of("brain") == "loss_limit_brain"
    assert sell.origin_of("you") == "loss_limit_you" and sell.origin_of("account") == "loss_limit"


# -- the setting and the record: the migration ------------------------------------------------------
def _saved(doc: dict) -> None:
    settings.path().parent.mkdir(parents=True, exist_ok=True)
    settings.path().write_text(json.dumps(doc), encoding="utf-8")


def test_a_version_1_setting_reads_as_the_account_line_unchanged():
    _saved({"schema_version": 1, "limit_usd": 405, "warn": False, "no_new_buys": True, "auto_sell": True,
            "set_at": NOW})
    assert settings.current() == {"limit_usd": 405, "you_usd": None, "claude_usd": 500, "brain_usd": 500,
                                  "warn": False, "no_new_buys": True, "auto_sell": True, "set_at": NOW,
                                  "source": "operator", "error": None, "notes": []}
    settings.update({"claude_usd": 300}, now=NOW + 1)                           # the next save writes version 3
    doc = json.loads(settings.path().read_text(encoding="utf-8"))
    assert doc == {"schema_version": 3, "limit_usd": 405, "you_usd": None, "claude_usd": 300, "brain_usd": 500,
                   "warn": False, "no_new_buys": True, "auto_sell": True, "set_at": NOW + 1}


def test_a_version_2_setting_keeps_your_lines_and_drops_the_bots_line_saying_so():
    """The operator's own numbers and checkboxes come through untouched; only the retired Bots line goes."""
    _saved({"schema_version": 2, "limit_usd": 1500, "you_usd": 300, "bots_usd": 750, "warn": False,
            "no_new_buys": True, "auto_sell": True, "set_at": NOW})
    got = settings.current()
    assert (got["limit_usd"], got["you_usd"], got["warn"], got["no_new_buys"], got["auto_sell"], got["set_at"]) == (
        1500, 300, False, True, True, NOW)
    assert (got["claude_usd"], got["brain_usd"], got["source"], got["error"]) == (500, 500, "operator", None)
    assert "bots_usd" not in got
    assert got["notes"] == ["The Bots line is retired (ADR 072): its limit was dropped. Claude and the brain each "
                            "have their own line now."]
    assert json.loads(settings.path().read_text(encoding="utf-8"))["schema_version"] == 2    # a read rewrites nothing
    settings.update({"warn": True}, now=NOW + 5)
    doc = json.loads(settings.path().read_text(encoding="utf-8"))
    assert doc == {"schema_version": 3, "limit_usd": 1500, "you_usd": 300, "claude_usd": 500, "brain_usd": 500,
                   "warn": True, "no_new_buys": True, "auto_sell": True, "set_at": NOW + 5}
    assert settings.current()["notes"] == []                                    # said until the next save


def test_a_version_2_setting_with_no_bots_line_has_nothing_to_say():
    _saved({"schema_version": 2, "limit_usd": 2000, "you_usd": None, "bots_usd": None, "warn": True,
            "no_new_buys": True, "auto_sell": False, "set_at": NOW})
    got = settings.current()
    assert got["notes"] == [] and got["limit_usd"] == 2000 and got["you_usd"] is None and got["claude_usd"] == 500


def test_a_version_3_setting_reads_back_and_a_missing_trader_line_is_its_default():
    _saved({"schema_version": 3, "limit_usd": 900, "you_usd": 250, "claude_usd": None, "brain_usd": 2500,
            "warn": True, "no_new_buys": False, "auto_sell": False, "set_at": NOW})
    got = settings.current()
    assert (got["limit_usd"], got["you_usd"], got["claude_usd"], got["brain_usd"]) == (900, 250, None, 2500)
    assert settings.lines_on(got) == ["account", "you", "brain"]                # an explicit null is no line
    settings.reset_for_tests()
    _saved({"schema_version": 3, "limit_usd": 900, "you_usd": None, "warn": True, "no_new_buys": True,
            "auto_sell": False, "set_at": NOW})
    assert (settings.current()["claude_usd"], settings.current()["brain_usd"]) == (500, 500)


def test_a_version_1_record_keeps_todays_trip_on_the_account_line():
    state.path().parent.mkdir(parents=True, exist_ok=True)
    day = state.desk_day(NOW)[0]
    state.path().write_text(json.dumps({"schema_version": 1, "day": day, "accounts": {
        "paper": {"tripped_at": NOW, "tripped_loss": 451.03, "limit_usd": 405}}}), encoding="utf-8")
    assert state.record("paper", NOW + 5)["tripped_loss"] == 451.03
    assert state.record("paper", NOW + 5, line="claude") == {}
    assert _held(NOW + 5) == (True, True, True)                                 # the upgrade lifts no lock


def test_a_version_2_record_keeps_your_trips_and_drops_the_bots_line():
    state.path().parent.mkdir(parents=True, exist_ok=True)
    day = state.desk_day(NOW)[0]
    settings.update({"you_usd": 300})
    state.path().write_text(json.dumps({"schema_version": 2, "day": day, "accounts": {"paper": {
        "you": {"tripped_at": NOW, "tripped_loss": 310.0, "limit_usd": 300},
        "bots": {"tripped_at": NOW, "tripped_loss": 510.0, "limit_usd": 500}}}}), encoding="utf-8")
    _day, records, error = state.records(NOW + 5)
    assert error is None and set(records["paper"]) == {"you"} and records["paper"]["you"]["tripped_loss"] == 310.0
    assert _held(NOW + 5) == (True, False, False)
    state.write("paper", {"warned_at": NOW + 6}, NOW + 6, line="claude")       # the next write is version 3
    doc = json.loads(state.path().read_text(encoding="utf-8"))
    assert doc["schema_version"] == 3 and set(doc["accounts"]["paper"]) == {"you", "claude"}


def test_the_side_lines_rules():
    settings.update({"you_usd": 300, "claude_usd": 750, "brain_usd": 2500})
    got = settings.current()
    assert (got["you_usd"], got["claude_usd"], got["brain_usd"]) == (300, 750, 2500)
    settings.update({"you_usd": None, "brain_usd": None})                       # null turns a line off
    assert settings.lines_on(settings.current()) == ["account", "claude"]
    for bad in ({"you_usd": 9}, {"claude_usd": 10.5}, {"brain_usd": "x"}, {"you_usd": True}, {"limit_usd": None},
                {"claude_usd": 1_000_001}):
        with pytest.raises(settings.Invalid):
            settings.update(bad)
    with pytest.raises(settings.Invalid, match="The Bots line is retired"):
        settings.update({"bots_usd": 500})
    assert "bots_usd" not in settings.current()


def test_saves_sent_together_each_keep_their_change(monkeypatch):
    """Two saves at once both read the same setting; one lock keeps each change (the order size limit's fix)."""
    import threading
    import time as _time

    from capture import manifest_io

    real = manifest_io.write_json_atomic

    def slow(path, doc):
        _time.sleep(0.05)
        real(path, doc)

    monkeypatch.setattr(manifest_io, "write_json_atomic", slow)
    saves = [{"you_usd": 300}, {"brain_usd": 2500}, {"warn": False}]
    threads = [threading.Thread(target=settings.update, args=(patch,)) for patch in saves]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    settings.reset_for_tests()                                          # read back what the file holds
    got = settings.current()
    assert (got["you_usd"], got["brain_usd"], got["warn"], got["claude_usd"]) == (300, 2500, False, 500)


# -- the venue door and the wire ----------------------------------------------------------------------
def test_the_venue_door_lets_your_line_sell_on_live_but_never_a_traders_line(monkeypatch):
    from execution import venue_door
    from execution.models import ExecutionCommand

    def close(origin, target="live"):
        return ExecutionCommand(operation="place", idempotency_key="k", source="flatten", symbol="A", side="SELL",
                                qty=1, order_type="MKT", target_venue=target, origin=origin, intent="flatten")

    monkeypatch.setattr(venue_door, "ibkr_connected", lambda: True)
    monkeypatch.setattr(venue_door, "live_session_refusal", lambda: None)
    assert venue_door.target_refusal(close("loss_limit_you")) is None
    assert "never trades Live" in venue_door.target_refusal(close("loss_limit_claude"))
    assert "the brain never trades Live" in venue_door.target_refusal(close("loss_limit_brain"))
    assert "never trades Live" in venue_door.target_refusal(close("loss_limit_bots"))      # a retired origin
    for origin in ("loss_limit_claude", "loss_limit_brain"):
        assert venue_door.target_refusal(close(origin, "paper")) is None
        cancel = ExecutionCommand(operation="cancel", idempotency_key="k", source="cancel_working", symbol="A",
                                  order_id=7, target_venue="paper", origin=origin)
        assert venue_door.target_refusal(cancel) is None


@pytest.fixture
def client():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from loss_limit.routes import router

    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


def test_the_wire_names_each_line(client):
    got = client.put("/api/loss-limit", json={"brain_usd": 2500, "claude_usd": None}).json()
    assert got["schema_version"] == 3
    assert got["settings"]["brain_usd"] == 2500 and got["settings"]["claude_usd"] is None
    assert got["settings"]["you_usd"] is None and got["settings"]["notes"] == []
    state.write("paper", {"tripped_at": NOW, "tripped_loss": 2510.0, "limit_usd": 2500}, line="brain")
    paper = client.get("/api/loss-limit").json()["accounts"]["paper"]
    assert set(paper["lines"]) == {"account", "you", "claude", "brain"}
    assert paper["lines"]["brain"]["on"] is True and paper["lines"]["claude"]["on"] is False
    assert paper["lines"]["you"]["on"] is False
    assert paper["lines"]["brain"]["tripped_loss"] == 2510.0
    assert paper["lines"]["brain"]["no_new_buys"]["line"] == "brain"
    assert set(paper["no_new_buys"]) == {"you", "claude", "brain"}
    assert paper["no_new_buys"]["you"] is None and paper["no_new_buys"]["claude"] is None
    assert paper["no_new_buys"]["brain"]["line"] == "brain"
    bad = client.put("/api/loss-limit", json={"you_usd": 5})
    assert bad.status_code == 400 and "Your trades' limit" in bad.json()["detail"]
    assert bad.headers["X-Nova-Reason"] == "LOSS_LIMIT_INVALID"


def test_the_wire_refuses_the_retired_bots_line(client):
    bots = client.put("/api/loss-limit", json={"bots_usd": 500})
    assert bots.status_code == 400 and bots.headers["X-Nova-Reason"] == "LOSS_LIMIT_INVALID"
    assert "The Bots line is retired" in bots.json()["detail"]
    assert "bots_usd" not in client.get("/api/loss-limit").json()["settings"]


def test_the_wire_splits_a_stock_by_the_four_books(client):
    got = count([Fill("B", 200, 5.0, 1.0, "claude", 3)], {"B": Held(200, 4.5)})
    asyncio.run(watch.check("paper", got, NOW))
    stock = client.get("/api/loss-limit").json()["accounts"]["paper"]["stocks"][0]
    assert set(stock["by"]) == {"you", "claude", "brain", "earlier_bots"}
    assert stock["by"]["claude"] == {"pnl": -101.0, "shares": 200.0}
    lines = client.get("/api/loss-limit").json()["accounts"]["paper"]["lines"]
    assert lines["claude"]["pnl"] == -101.0 and lines["claude"]["loss"] == 101.0 and lines["you"]["pnl"] == 0.0


def test_only_the_operator_changes_the_loss_limits(client):
    """Each AI trader's line is its own day stop: neither Claude's seat nor the brain's program moves it."""
    for header in ({"X-Agent-Seat": "token"}, {"X-Nova-Brain-Session": "brain-1"}):
        got = client.put("/api/loss-limit", json={"claude_usd": 5000, "brain_usd": 5000}, headers=header)
        assert got.status_code == 409 and got.headers["X-Nova-Reason"] == "TRADER_OPERATOR_ONLY"
        assert "Only you change the loss limits" in got.json()["detail"]
    assert settings.current()["claude_usd"] == 500 and settings.current()["brain_usd"] == 500
