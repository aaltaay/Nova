"""The news-halt fact on the live catalyst verdict (#897): Nasdaq's halt list answering is one fact, a row
for the symbol another. While the list is not answering the fact is unknown -- with the reason and the
list's age -- never "no halt"; a fresh list that does not name the symbol verifies there is none."""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from catalysts import live
from constants import NASDAQ_TRADE_HALT_RSS_FRESH_SEC
from ibkr import nasdaq_halt_feed
from move_reason.rules import read
from setup_scanner import grade as grade_mod
from tests.test_move_reason_rules import facts

ET = ZoneInfo("America/New_York")
# Wednesday 2026-09-16 11:30 ET; the prior session closed Tuesday 16:00 ET.
NOW = datetime(2026, 9, 16, 11, 30, tzinfo=ET).timestamp()
PRIOR_CLOSE = datetime(2026, 9, 15, 16, 0, tzinfo=ET).timestamp()
EMPTY = '<?xml version="1.0"?><rss version="2.0"><channel><title>NASDAQTrader.com</title></channel></rss>'


def halt_list(*rows: tuple[str, str, str, str]) -> str:
    """Nasdaq's list with one item per ``(symbol, code, halt HH:MM:SS, trade resumption HH:MM:SS or '')``."""
    items = "".join(
        f"<item><title>{sym}</title><ndaq:HaltDate>09/16/2026</ndaq:HaltDate><ndaq:HaltTime>{at}</ndaq:HaltTime>"
        f"<ndaq:IssueSymbol>{sym}</ndaq:IssueSymbol><ndaq:ReasonCode>{code}</ndaq:ReasonCode>"
        f"<ndaq:ResumptionDate>{'09/16/2026' if resume else ''}</ndaq:ResumptionDate>"
        f"<ndaq:ResumptionQuoteTime>{resume}</ndaq:ResumptionQuoteTime>"
        f"<ndaq:ResumptionTradeTime>{resume}</ndaq:ResumptionTradeTime></item>"
        for sym, code, at, resume in rows)
    return ('<?xml version="1.0"?><rss version="2.0" xmlns:ndaq="http://www.nasdaqtrader.com/"><channel>'
            f"<title>NASDAQTrader.com</title>{items}</channel></rss>")


@pytest.fixture(autouse=True)
def _clean():
    live.reset_for_testing()
    nasdaq_halt_feed.reset()
    live.record(["ACME"], [], start=PRIOR_CLOSE, through=NOW)     # a news source looked and found nothing
    yield
    live.reset_for_testing()
    nasdaq_halt_feed.reset()


def halt(now: float = NOW) -> tuple:
    v = live.verdict_for("ACME", now)
    return v["news_pending"], v["halt_code"], v["halt_source"]["status"], v["halt_source"]["age_sec"]


def rung(v: dict | None) -> dict:
    out = read(facts(change_pct=0.4, catalyst=v), NOW)
    return next(s for s in out["likely"]["steps"] if s["kind"] == "news_pending")


def test_before_the_first_read_the_news_halt_is_unknown():
    assert halt() == (None, None, "pending", None)
    step = rung(live.compact(live.verdict_for("ACME", NOW)))
    assert step["fits"] is None
    assert step["why"] == "News halt unknown: Nasdaq's halt list has not been read yet"


def test_a_failed_first_read_is_unknown():
    def fail() -> str:
        raise OSError("nasdaq unreachable")

    nasdaq_halt_feed.refresh(now=NOW - 20, fetch=fail)
    assert halt() == (None, None, "down", None)
    assert rung(live.verdict_for("ACME", NOW))["why"] == (
        "News halt unknown: Nasdaq's halt list did not answer (never read)")


def test_a_page_that_is_not_the_list_is_unknown():
    nasdaq_halt_feed.refresh(now=NOW - 20, xml_text="<html>halt page</html>")
    assert halt()[:3] == (None, None, "down")


def test_a_fresh_empty_list_verifies_no_news_halt():
    nasdaq_halt_feed.refresh(now=NOW - 20, xml_text=EMPTY)
    assert halt() == (False, None, "empty", 20.0)
    step = rung(live.verdict_for("ACME", NOW))
    assert (step["fits"], step["why"]) == (False, "No news halt open (T1 / T12)")


def test_a_fresh_list_without_the_symbol_verifies_no_news_halt():
    # The feed's own overlay says "pending" for a symbol it does not list; the list answering is what verifies.
    nasdaq_halt_feed.refresh(now=NOW - 20, xml_text=halt_list(("OTHER", "T1", "10:10:00", "")))
    assert nasdaq_halt_feed.overlay_for("ACME")["status"] == "pending"
    assert halt() == (False, None, "ok", 20.0)


def test_a_good_read_that_aged_out_is_unknown_and_says_its_age():
    nasdaq_halt_feed.refresh(now=NOW - NASDAQ_TRADE_HALT_RSS_FRESH_SEC - 540, xml_text=EMPTY)
    assert halt() == (None, None, "stale", NASDAQ_TRADE_HALT_RSS_FRESH_SEC + 540)
    step = rung(live.verdict_for("ACME", NOW))
    assert step["fits"] is None
    assert step["why"] == "News halt unknown: Nasdaq's halt list is out of date (last read 12 min ago)"


def test_a_cached_news_halt_after_a_failed_read_is_last_known_not_current():
    def fail() -> str:
        raise OSError("nasdaq unreachable")

    nasdaq_halt_feed.refresh(now=NOW - 400, xml_text=halt_list(("ACME", "T1", "10:10:00", "")))
    nasdaq_halt_feed.refresh(now=NOW - 100, fetch=fail)
    assert nasdaq_halt_feed.overlay_for("ACME")["status"] == "ok"     # the cached row still reads "ok"
    assert halt() == (None, "T1", "down", 400.0)
    step = rung(live.verdict_for("ACME", NOW))
    assert step["fits"] is None
    assert step["why"] == ("News halt unknown: Nasdaq's halt list did not answer (last read 7 min ago); "
                           "that read listed a T1 halt")


@pytest.mark.parametrize("code", ["T1", "T12"])
def test_an_open_news_halt_is_pending_until_its_resumption(code):
    nasdaq_halt_feed.refresh(now=NOW - 20, xml_text=halt_list(("ACME", code, "10:10:00", "")))
    assert halt()[:3] == (True, code, "ok")
    assert rung(live.verdict_for("ACME", NOW))["fits"] is True
    nasdaq_halt_feed.refresh(now=NOW - 10, xml_text=halt_list(("ACME", code, "10:10:00", "11:00:00")))
    assert halt()[:3] == (False, code, "ok")


def test_an_luld_pause_is_never_a_news_halt():
    nasdaq_halt_feed.refresh(now=NOW - 20, xml_text=halt_list(("ACME", "LUDP", "11:25:00", "")))
    assert halt()[:3] == (False, "LUDP", "ok")


def test_a_halt_list_that_cannot_be_read_at_all_is_unknown(monkeypatch):
    def boom(_symbol):
        raise RuntimeError("overlay broke")

    monkeypatch.setattr(nasdaq_halt_feed, "overlay_for", boom)
    assert halt() == (None, None, "error", None)
    assert rung(live.verdict_for("ACME", NOW))["why"] == "News halt unknown: the halt record could not be read"


def test_the_unknown_survives_the_wire_and_the_pillar_and_the_confidence():
    wire = live.compact(live.verdict_for("ACME", NOW))
    assert wire["news_pending"] is None and wire["halt_source"] == {"status": "pending", "age_sec": None}
    assert grade_mod.news_pillar(wire) is None                      # unknown, never a failed "no news"
    out = read(facts(change_pct=0.9, volume=5_000_000, float_shares=1_000_000, catalyst=wire), NOW)
    assert out["likely"]["confidence"] == "possible"
    assert out["likely"]["label"].endswith("news halt unknown")
    # A catalyst somebody read stays the call, whatever the halt list says.
    news = {**wire, "verdict": "catalyst", "category": "fda_regulatory", "strength": "strong", "title": "Approval"}
    assert grade_mod.news_pillar(news) is True
    assert (read(facts(catalyst=news), NOW)["likely"]["kind"], read(facts(catalyst=news), NOW)["likely"]["confidence"]) \
        == ("news", "likely")


def test_no_verdict_at_all_never_says_no_halt():
    step = rung(None)
    assert (step["fits"], step["why"]) == (None, "News halt unknown: not checked yet")
    # A verdict from before the field existed reads as it always did.
    legacy = rung({"verdict": "none_found", "sources_answered": ["alpaca"]})
    assert (legacy["fits"], legacy["why"]) == (False, "No news halt open (T1 / T12)")
