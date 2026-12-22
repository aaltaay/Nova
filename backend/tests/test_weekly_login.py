"""IBKR's weekly phone login, asked for on Sunday evening (#14). No Gateway is started, stopped or read here."""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from constants_relogin import WEEKLY_LOGIN_AT_ENV, WEEKLY_LOGIN_RETRY_SEC, WEEKLY_LOGIN_TRIES
from ibkr import weekly_login as wl

ET = ZoneInfo("America/New_York")
SEVEN = 19 * 60
DOWN = wl.Serving(ready=False)


def et(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=ET)


def serving(text: str) -> wl.Serving:
    return wl.Serving(ready=True, since=et(text).timestamp())


def decide(now: str, *, at=SEVEN, gateway=DOWN, tries=(), prompt_fresh=False) -> str:
    return wl.decide(et(now), at=at, serving=gateway, tries=None if tries is None else list(tries), prompt_fresh=prompt_fresh)


# ── the time the operator sets ──────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize(("raw", "minute"), [("19:00", 1140), (" 8:00 ", 480), ("22:00", 1320), ("", None), ("  ", None)])
def test_the_time_is_read_as_new_york_minutes_and_empty_is_off(raw, minute):
    assert wl.read_time(raw) == (minute, None)


@pytest.mark.parametrize("raw", ["7 PM", "1900", "19:5", "19:60", "24:00", "07:59", "22:01", "23:45", "-1:00", "on"])
def test_a_time_nova_cannot_ask_at_is_off_and_said(raw):
    at, problem = wl.read_time(raw)
    assert at is None and repr(raw) in problem and WEEKLY_LOGIN_AT_ENV in problem


def _login_row(weekly):
    from diagnostics.collect_gateway import gateway_rows

    rows = gateway_rows(
        enabled=True, session={"state": "ready", "usable": True, "transport_up": True, "reason": "ok", "generation": 1, "mode": "live"},
        ports={"live_port": 4001, "paper_port": 4002, "live_reachable": True, "paper_reachable": False, "host": "127.0.0.1"},
        ibc={"second_factor_pending": False, "launcher_present": True, "weekly_login": weekly}, last_error=None,
        attach={"attempts_in_window": 0}, heal={},
    )
    return next(row for row in rows if row["id"] == "gateway_ibc_login")


def test_the_desk_says_when_nova_asks_and_warns_about_a_time_it_cannot_read(monkeypatch):
    monkeypatch.delenv(WEEKLY_LOGIN_AT_ENV, raising=False)
    off = _login_row(wl.status())
    assert off["state"] == "ok" and "Sunday" not in off["detail"]
    monkeypatch.setenv(WEEKLY_LOGIN_AT_ENV, "19:00")
    on = _login_row(wl.status())
    assert on["state"] == "ok" and "Sunday at 19:00 ET" in on["detail"] and on["evidence"]["weekly_login"]["at"] == "19:00"
    monkeypatch.setenv(WEEKLY_LOGIN_AT_ENV, "7 PM")
    wrong = _login_row(wl.status())
    assert wrong["state"] == "warn" and "'7 PM'" in wrong["cause"] and "HH:MM" in wrong["fix"]


# ── when it asks ────────────────────────────────────────────────────────────────────────────────────

def test_last_weeks_gateway_is_asked_for_a_new_login_on_sunday_evening():
    # 2026-12-20: the Gateway serving since Saturday's 11:45 PM restart worked all Sunday and lost its login that night.
    assert decide("2026-12-20 19:00", gateway=serving("2026-12-19 23:45")) == wl.ASK


def test_a_gateway_that_is_down_is_asked_for_too():
    assert decide("2026-12-20 19:00") == wl.ASK


@pytest.mark.parametrize(("now", "why"), [
    ("2026-12-19 19:00", "not_sunday"), ("2026-12-21 19:00", "not_sunday"),
    ("2026-12-20 18:59", "too_early"), ("2026-12-20 23:29", wl.ASK), ("2026-12-20 23:30", "too_late"),
])
def test_only_on_sunday_from_the_set_time_until_the_gateways_own_restart_is_near(now, why):
    assert decide(now) == why


def test_off_means_off():
    assert decide("2026-12-20 19:00", at=None) == "off"


@pytest.mark.parametrize(("since", "why"), [
    ("2026-12-20 00:59", wl.ASK), ("2026-12-20 01:00", "logged_in"), ("2026-12-20 12:36", "logged_in"),
])
def test_a_gateway_started_after_the_reset_already_has_this_weeks_login(since, why):
    assert decide("2026-12-20 19:00", gateway=serving(since)) == why


def test_a_serving_gateway_of_unknown_age_is_left_alone():
    assert decide("2026-12-20 19:00", gateway=wl.Serving(ready=True, since=None)) == "gateway_start_unknown"


def test_the_reset_is_new_york_time_on_the_days_the_clock_changes():
    # 2026-11-01 (back) and 2027-03-14 (forward): a Gateway started before 01:00 that Sunday holds last week's login.
    for day in ("2026-11-01", "2027-03-14"):
        assert decide(f"{day} 19:00", gateway=serving(f"{day} 00:30")) == wl.ASK
        assert decide(f"{day} 19:00", gateway=serving(f"{day} 04:00")) == "logged_in"


# ── never a loop ────────────────────────────────────────────────────────────────────────────────────

def test_a_second_request_waits_its_time_and_there_is_no_third():
    first = et("2026-12-20 19:00")
    second = first + timedelta(seconds=WEEKLY_LOGIN_RETRY_SEC)
    assert decide("2026-12-20 19:30", tries=[first.timestamp()]) == "waiting"
    assert decide(second.strftime("%Y-%m-%d %H:%M"), tries=[first.timestamp()]) == wl.ASK
    assert decide("2026-12-20 23:00", tries=[first.timestamp(), second.timestamp()]) == "tries_used"
    assert WEEKLY_LOGIN_TRIES == 2


def test_a_prompt_somebody_may_be_answering_is_not_replaced():
    assert decide("2026-12-20 19:00", prompt_fresh=True) == "prompt_open"


def test_a_count_that_cannot_be_read_asks_nothing():
    assert decide("2026-12-20 19:00", tries=None) == "count_unreadable"


# ── the count on disk ───────────────────────────────────────────────────────────────────────────────

def test_the_count_is_this_sundays():
    assert wl.read_tries("2026-12-20") == []
    wl._write_tries("2026-12-20", [1.0])
    assert wl.read_tries("2026-12-20") == [1.0]
    assert wl.read_tries("2026-12-27") == []


@pytest.mark.parametrize("text", ["", "{", "[]", json.dumps({"schema_version": 2, "sunday": "2026-12-20", "tries": []}),
                                  json.dumps({"schema_version": 1, "sunday": "2026-12-20"}),
                                  json.dumps({"schema_version": 1, "sunday": "2026-12-20", "tries": ["soon"]})])
def test_a_count_that_is_not_one_is_said_and_never_read_as_none_used(text, caplog):
    wl._path().write_text(text, encoding="utf-8")
    assert wl.read_tries("2026-12-20") is None
    assert "cannot be read" in caplog.text


# ── one check of the loop ───────────────────────────────────────────────────────────────────────────

@pytest.fixture
def desk(monkeypatch):
    """The desk around ``tick``: what the Gateway answers, every login started and every word to the phone."""
    from ibkr import client, launch_gateway, safety
    from phone_notify import tell as teller

    seen = {"launched": [], "told": [], "ok": True, "gateway": serving("2026-12-19 23:45")}

    def launch(mode, **kwargs):
        seen["launched"].append((mode, kwargs, wl.read_tries("2026-12-20")))
        return {"ok": seen["ok"], "action": "launched_ibc" if seen["ok"] else "missing_ibc", "message": "m"}

    monkeypatch.setenv(WEEKLY_LOGIN_AT_ENV, "19:00")
    monkeypatch.setattr(client, "is_enabled", lambda: True)
    monkeypatch.setattr(safety, "gateway_mode", lambda: "live")
    monkeypatch.setattr(wl, "_serving", lambda: seen["gateway"])
    monkeypatch.setattr(wl, "_prompt_fresh", lambda: False)
    monkeypatch.setattr(launch_gateway, "launch_or_focus_gateway", launch)
    monkeypatch.setattr(teller, "tell", lambda name, **kwargs: seen["told"].append((name, kwargs)))
    return seen


def tick(text: str) -> str:
    return wl.tick(et(text).timestamp())


def test_one_evening_unanswered(desk):
    said = [tick(f"2026-12-20 {hhmm}") for hhmm in ("18:59", "19:00", "19:01", "19:44", "19:45", "19:46", "22:00", "23:29", "23:30")]
    assert said == ["too_early", wl.ASK, "waiting", "waiting", wl.ASK, "tries_used", "tries_used", "tries_used", "too_late"]
    fresh = {"force_restart": True, "force_fresh_login": True}
    assert [(mode, kwargs) for mode, kwargs, _ in desk["launched"]] == [("live", fresh), ("live", fresh)]
    assert desk["told"] == [("gateway_login", {"last": False}), ("gateway_login", {"last": True})]


def test_an_approved_login_ends_the_evening(desk):
    assert tick("2026-12-20 19:00") == wl.ASK
    desk["gateway"] = serving("2026-12-20 19:00")
    assert [tick("2026-12-20 19:02"), tick("2026-12-20 21:00")] == ["logged_in", "logged_in"]
    assert len(desk["launched"]) == 1


def test_a_request_is_counted_on_disk_before_the_gateway_is_touched(desk):
    tick("2026-12-20 19:00")
    assert desk["launched"][0][2] == [et("2026-12-20 19:00").timestamp()]


def test_a_count_that_cannot_be_written_starts_nothing(desk, monkeypatch):
    monkeypatch.setattr(wl, "_write_tries", lambda *_: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(OSError):
        tick("2026-12-20 19:00")
    assert desk["launched"] == [] and desk["told"] == []


def test_a_login_that_could_not_be_started_is_logged_and_the_phone_is_not_told(desk, caplog):
    desk["ok"] = False
    assert tick("2026-12-20 19:00") == wl.ASK
    assert desk["told"] == [] and "could not be started" in caplog.text
    assert tick("2026-12-20 19:01") == "waiting"


def test_nothing_is_read_or_asked_on_another_day_or_with_ibkr_off(desk, monkeypatch):
    from ibkr import client

    monkeypatch.setattr(wl, "_serving", lambda: pytest.fail("the Gateway was read"))
    assert tick("2026-12-21 19:00") == "not_sunday"
    monkeypatch.setattr(client, "is_enabled", lambda: False)
    assert tick("2026-12-20 19:00") == "ibkr_off"
    monkeypatch.setattr(client, "is_enabled", lambda: True)
    monkeypatch.delenv(WEEKLY_LOGIN_AT_ENV)
    assert tick("2026-12-20 19:00") == "off"
    assert desk["launched"] == []


def test_the_age_of_the_gateway_is_its_newest_process(monkeypatch):
    from ibkr import client, gateway_process, port_diagnostics, safety
    from winapi import processes

    probed: list[int] = []
    monkeypatch.setattr(safety, "gateway_mode", lambda: "live")
    monkeypatch.setattr(port_diagnostics, "probe_port", lambda host, port, **_: probed.append(port) or probed[-1] is None)

    monkeypatch.setattr(gateway_process, "pids", lambda: (1, 2, 3))
    monkeypatch.setattr(processes, "created_at", {1: 100.0, 2: None, 3: 300.0}.get)
    monkeypatch.setattr(client, "is_ready", lambda: True)
    assert wl._serving() == wl.Serving(True, 300.0)
    monkeypatch.setattr(gateway_process, "pids", lambda: (2,))
    assert wl._serving() == wl.Serving(True, None)
    assert probed == []                                   # a ready session is enough: nothing is dialled
    monkeypatch.setattr(client, "is_ready", lambda: False)
    assert wl._serving() == DOWN and probed == [4001]


def test_novas_own_connection_dropping_for_a_moment_is_not_a_lost_login(monkeypatch):
    from ibkr import client, gateway_process, port_diagnostics
    from winapi import processes

    monkeypatch.setattr(client, "is_ready", lambda: False)
    monkeypatch.setattr(port_diagnostics, "probe_port", lambda host, port, **_: True)
    monkeypatch.setattr(gateway_process, "pids", lambda: (7,))
    monkeypatch.setattr(processes, "created_at", lambda pid: et("2026-12-20 10:00").timestamp())
    assert decide("2026-12-20 19:00", gateway=wl._serving()) == "logged_in"


def test_the_loop_starts_only_when_the_operator_set_a_time(monkeypatch):
    import app_runtime_tasks as tasks

    names: list[str] = []

    def create_task(coro, name=None):
        names.append(name)
        coro.close()
        return object()

    monkeypatch.setattr(tasks.asyncio, "create_task", create_task)
    monkeypatch.delenv(WEEKLY_LOGIN_AT_ENV, raising=False)
    tasks.spawn_runtime_tasks()
    assert "ibkr.weekly_login" not in names
    monkeypatch.setenv(WEEKLY_LOGIN_AT_ENV, "19:00")
    tasks.spawn_runtime_tasks()
    assert names.count("ibkr.weekly_login") == 1


def test_the_checklist_carries_the_weekly_login(monkeypatch):
    from diagnostics import gather

    monkeypatch.setenv(WEEKLY_LOGIN_AT_ENV, "19:00")
    monkeypatch.setattr("ibkr.client.is_enabled", lambda: False)      # no port is dialled
    assert gather._gateway_inputs()["ibc"]["weekly_login"]["at"] == "19:00"
