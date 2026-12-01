"""Each AI trader's limits as Settings saves them (ADR 072 decision 7, ``traders.md`` "The limits"):
``PUT /api/traders/{trader}/limits``, the file it rewrites, and Claude's seat and the brain's door reading it.
"""
from __future__ import annotations

import asyncio
import json

import pytest

from tests import traders_paper as desk
from tests.traders_paper import at, brain_door, claude_seat
from traders import limits

DEFAULTS = {"max_shares": 1000, "risk_usd": 150, "budget_usd": 25_000, "flat_by": "15:55"}


@pytest.fixture
def paper(monkeypatch, short_market_open):
    with desk.desk(monkeypatch) as p:
        yield p


def _file() -> dict:
    return json.loads(limits.path().read_text(encoding="utf-8"))


def _write(doc: dict) -> None:
    limits.path().parent.mkdir(parents=True, exist_ok=True)
    limits.path().write_text(json.dumps(doc), encoding="utf-8")


# -- the file ---------------------------------------------------------------------------------------------
def test_a_save_changes_one_trader_and_writes_both_rows_whole():
    assert limits.update("brain", {"max_shares": 2000, "risk_usd": 500}, now=1000.0) == {
        **DEFAULTS, "max_shares": 2000, "risk_usd": 500}
    assert _file() == {"schema_version": 1, "set_at": 1000.0, "traders": {
        "claude": DEFAULTS, "brain": {**DEFAULTS, "max_shares": 2000, "risk_usd": 500}}}
    limits.update("claude", {"flat_by": "11:00", "budget_usd": 5000}, now=1001.0)
    assert limits.of("brain") == {**DEFAULTS, "max_shares": 2000, "risk_usd": 500}       # the other row is kept
    assert limits.of("claude") == {**DEFAULTS, "flat_by": "11:00", "budget_usd": 5000}
    assert limits.flat_by_hm("claude") == (11, 0) and limits.flat_by_hm("brain") == (15, 55)


def test_a_file_with_only_the_brains_row_reads_unchanged_and_survives_a_save_of_claudes():
    """A file written by hand before Settings could: a brain row alone, with a text ``set_at``."""
    brain = {"max_shares": 1000, "risk_usd": 2500, "budget_usd": 25_000, "flat_by": "15:55"}
    _write({"schema_version": 1, "traders": {"brain": brain}, "set_at": "2026-12-01T04:35:00Z"})
    rows, error = limits.read()
    assert error is None and rows == {"claude": DEFAULTS, "brain": brain}
    limits.update("claude", {"max_shares": 300})
    assert limits.of("brain") == brain and _file()["traders"]["brain"] == brain
    assert limits.of("claude") == {**DEFAULTS, "max_shares": 300}
    assert isinstance(_file()["set_at"], float)


@pytest.mark.parametrize(("patch", "words"), [
    ({"max_shares": 0}, "Max shares is between 1 and 10,000"),
    ({"max_shares": 10_001}, "Max shares is between 1 and 10,000"),
    ({"max_shares": 12.5}, "Max shares is a whole number"),
    ({"risk_usd": True}, "Risk a trade is a whole number"),
    ({"risk_usd": 10_001}, "Risk a trade is between 1 and 10,000"),
    ({"budget_usd": 99}, "Budget is between 100 and 1,000,000"),
    ({"flat_by": "16:00"}, "Flat by is an ET time from 09:30 to 15:55"),
    ({"flat_by": "9:45"}, "Flat by is an ET time from 09:30 to 15:55"),
    ({"flat_by": 1555}, "Flat by is an ET time"),
    ({"day_stop_usd": 1}, "Unknown limit day_stop_usd"),
    ({}, "Send {max_shares?"),
    ([], "Send {max_shares?"),
])
def test_a_value_out_of_its_rule_is_refused_in_words_and_changes_nothing(patch, words):
    limits.update("brain", {"max_shares": 400})
    before = _file()
    with pytest.raises(limits.Invalid, match=words.replace("{", r"\{").replace("?", r"\?")):
        limits.update("brain", patch)
    assert _file() == before
    with pytest.raises(limits.Invalid, match="no trader called"):
        limits.update("you", {"max_shares": 5})


def test_a_file_nova_cannot_use_reads_the_defaults_and_the_next_save_writes_a_fresh_one():
    _write({"schema_version": 9, "traders": {"brain": {"max_shares": 5}}})
    rows, error = limits.read()
    assert rows["brain"] == DEFAULTS and "version 9" in (error or "")
    limits.update("brain", {"max_shares": 250})
    assert limits.read() == ({"claude": DEFAULTS, "brain": {**DEFAULTS, "max_shares": 250}}, None)
    limits.path().write_text("{not json", encoding="utf-8")
    assert limits.read()[0]["brain"] == DEFAULTS and "could not read" in limits.read()[1]
    limits.update("claude", {"risk_usd": 75})
    assert limits.read() == ({"claude": {**DEFAULTS, "risk_usd": 75}, "brain": DEFAULTS}, None)


def test_saves_sent_together_each_keep_their_change(monkeypatch):
    import threading
    import time as _time

    from capture import manifest_io

    real = manifest_io.write_json_atomic

    def slow(path, doc):
        _time.sleep(0.05)
        real(path, doc)

    monkeypatch.setattr(manifest_io, "write_json_atomic", slow)
    saves = [("brain", {"max_shares": 2000}), ("claude", {"risk_usd": 90}), ("brain", {"flat_by": "12:00"})]
    threads = [threading.Thread(target=limits.update, args=save) for save in saves]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert limits.of("brain") == {**DEFAULTS, "max_shares": 2000, "flat_by": "12:00"}
    assert limits.of("claude") == {**DEFAULTS, "risk_usd": 90}


# -- the route --------------------------------------------------------------------------------------------
def test_put_limits_saves_and_answers_the_traders_shape(paper):
    got = paper.client.put("/api/traders/brain/limits", headers=paper.key,
                           json={"max_shares": 2000, "risk_usd": 500, "budget_usd": 40_000, "flat_by": "11:30"})
    assert got.status_code == 200, got.text
    body = got.json()
    assert body["schema_version"] == 1 and set(body["traders"]) == {"claude", "brain"}
    assert body["traders"]["brain"]["limits"] == {"max_shares": 2000, "risk_usd": 500, "budget_usd": 40_000,
                                                  "budget_used_usd": 0.0, "flat_by": "11:30"}
    assert body["traders"]["claude"]["limits"]["max_shares"] == 1000                    # Claude's row untouched
    assert paper.client.get("/api/traders").json()["traders"]["brain"]["limits"]["risk_usd"] == 500
    account = paper.client.get("/api/practice/account", params={"venue": "paper"}).json()
    assert account["books"]["brain"]["budget_usd"] == 40_000                             # its budget on the Account page


def test_put_limits_refuses_in_words(paper):
    bad = paper.client.put("/api/traders/claude/limits", headers=paper.key, json={"risk_usd": 0})
    assert bad.status_code == 400 and bad.json()["detail"] == {
        "reason": "TRADER_LIMITS_INVALID", "error": "Risk a trade is between 1 and 10,000"}
    unknown = paper.client.put("/api/traders/claude/limits", headers=paper.key, json={"daily_loss": 500})
    assert unknown.status_code == 400 and "Unknown limit daily_loss" in unknown.json()["detail"]["error"]
    nobody = paper.client.put("/api/traders/you/limits", headers=paper.key, json={"max_shares": 5})
    assert nobody.status_code == 404 and nobody.json()["detail"]["reason"] == "TRADER_UNKNOWN"
    assert paper.client.put("/api/traders/claude/limits", json={"max_shares": 5}).status_code in (401, 403)
    assert not limits.path().exists()                                 # nothing was written by a refused save


def test_only_the_operator_sets_a_traders_limits(paper):
    for header in ({"X-Agent-Seat": "token"}, {"X-Nova-Brain-Session": "brain-1"}):
        got = paper.client.put("/api/traders/brain/limits", headers={**paper.key, **header},
                               json={"risk_usd": 9000})
        assert got.status_code == 409 and got.json()["detail"]["reason"] == "TRADER_OPERATOR_ONLY"
    assert limits.of("brain") == DEFAULTS


def test_a_save_that_cannot_be_written_says_so_and_changes_nothing(paper, monkeypatch):
    from capture import manifest_io

    def full(path, doc):
        raise OSError("disk full")

    monkeypatch.setattr(manifest_io, "write_json_atomic", full)
    got = paper.client.put("/api/traders/brain/limits", headers=paper.key, json={"max_shares": 5})
    assert got.status_code == 503 and got.json()["detail"]["reason"] == "TRADER_LIMITS_UNSAVED"
    assert limits.of("brain") == DEFAULTS


# -- who reads them ---------------------------------------------------------------------------------------
def test_claudes_seat_reads_its_limits_from_the_setting(paper):
    """Claude's code constants moved into the setting: with no file they are the same numbers."""
    from agent_trader import rules, view

    order = {"symbol": "SMPL", "qty": 600, "entry": 4.21, "stop": 4.00, "target": 4.60}
    assert rules.limits() == DEFAULTS and rules.shape_refusal(order) is None
    assert "over Claude's 1,000 a trade" in rules.shape_refusal({**order, "qty": 1200})
    assert "over Claude's $150 a trade" in rules.shape_refusal({**order, "stop": 3.90})
    assert view.status()["limits"] == {"max_shares": 1000, "max_risk_usd": 150.0}
    limits.update("claude", {"max_shares": 500, "risk_usd": 60})
    assert "over Claude's 500 a trade" in rules.shape_refusal(order)
    assert "over Claude's $60 a trade" in rules.shape_refusal({**order, "qty": 400})
    assert view.status()["limits"] == {"max_shares": 500, "max_risk_usd": 60.0}
    h = claude_seat(paper)
    got = paper.client.post("/api/agent/trader/order", headers=h, json={
        "kind": "limit", **order, "qty": 501, "stop": 4.20, "why": "x"})
    assert got.status_code == 409 and got.json()["detail"]["reason"] == "AGENT_LIMIT"
    assert "over Claude's 500 a trade" in got.json()["detail"]["error"]


def test_nova_sells_claudes_shares_at_the_flat_by_time_you_set(paper):
    from agent_trader import ledger, watcher

    limits.update("claude", {"flat_by": "10:35"})                     # the watcher reads it within two seconds
    h = claude_seat(paper)                                            # 10:30 ET; its lease runs ten minutes
    placed = paper.client.post("/api/agent/trader/order", headers=h, json={
        "kind": "limit", "symbol": "SMPL", "qty": 500, "entry": 4.25, "stop": 4.00, "target": 4.80, "why": "go"})
    assert placed.status_code == 200 and ledger.position("SMPL") == 500
    paper.market.now = at("10:34:30")
    asyncio.run(watcher.run_pass(now=paper.market.now))
    assert ledger.position("SMPL") == 500                             # not yet
    paper.market.now = at("10:35:30")
    asyncio.run(watcher.run_pass(now=paper.market.now))
    assert ledger.position("SMPL") == 0 and not ledger.working()
    events = [e["text"] for e in paper.client.get("/api/agent/trader").json()["events"] if e["kind"] == "day_close"]
    assert events and events[0].startswith("10:35 ET: Nova sold Claude's shares")
    late = paper.client.post("/api/agent/trader/order", headers=h, json={
        "kind": "limit", "symbol": "SMPL", "qty": 100, "entry": 4.25, "stop": 4.10, "target": 4.80, "why": "x"})
    assert late.status_code == 409 and "past Claude's flat-by time (10:35 ET)" in late.json()["detail"]["error"]
    claude = paper.client.get("/api/traders").json()["traders"]["claude"]
    assert claude["can_turn_on"] is False and claude["why_not_on"]["reason"] == "TRADER_PAST_FLAT_BY"


def test_the_brains_door_reads_its_limits_from_the_setting(paper):
    h = brain_door(paper)
    order = {"symbol": "GAPX", "qty": 1500, "limit": 1.95, "stop": 1.90, "target": 2.50, "why": "x"}
    over = paper.client.post("/api/brain/order", headers=h, json=order)
    assert over.status_code == 409 and "over the brain's 1,000 a trade" in over.json()["detail"]["error"]
    saved = paper.client.put("/api/traders/brain/limits", headers=paper.key, json={"max_shares": 2000})
    assert saved.status_code == 200
    assert paper.client.get("/api/brain", headers=h).json()["limits"]["max_shares"] == 2000
    assert paper.client.post("/api/brain/order", headers=h, json=order).status_code == 200
