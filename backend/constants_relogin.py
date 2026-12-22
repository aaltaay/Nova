"""Tunables for IB Gateway's full (phone) logins (#14): why one was needed, and asking for the weekly one.

Owners: ``ibkr/windows_restarts.py`` (reads Windows restart and sign-in
events), ``ibkr/relogin_reason.py`` (pure explanation) and
``ibkr/weekly_login.py`` (Sunday's login). Consumers: the diagnostics Gateway
rows and ``tools/premarket_verify.py``.
"""
from __future__ import annotations

# A restart counts as the reason for a full login only when the PC booted at
# most this long before that login. The Gateway's own 11:45 PM restart
# re-uses the saved login every night, so a boot older than a day cannot be
# what cost it.
RELOGIN_BOOT_WINDOW_SEC = 24 * 3600

# Restart events (System 1074) up to this long before a boot belong to that
# boot. Windows Update often restarts twice in a row; the earliest event in
# the window names who started the chain.
RELOGIN_RESTART_CHAIN_SEC = 30 * 60

# Boots closer together than this are one restart (the update's second
# reboot), reported once with the first boot's cause.
RELOGIN_BOOT_MERGE_SEC = 15 * 60

# An unexpected-shutdown record (System 6008) is written when the event log
# starts after the boot; allow this much slack between the two.
RELOGIN_UNEXPECTED_AFTER_BOOT_SEC = 10 * 60

# A first sign-in this long after the boot is worth saying: until someone
# signs in, Nova's scheduled tasks (Interactive logon type) do not run.
RELOGIN_SIGNIN_GAP_NOTE_SEC = 15 * 60

# ``wevtutil`` is read-only, but it is a process start: cap it.
RELOGIN_WEVTUTIL_TIMEOUT_SEC = 8.0
RELOGIN_WEVTUTIL_MAX_EVENTS = 400

# Restart initiators, by executable basename (lower case) -> plain label.
RELOGIN_WINDOWS_UPDATE_PROCESSES = frozenset({
    "mousocoreworker.exe",
    "trustedinstaller.exe",
    "usoclient.exe",
    "tiworker.exe",
    "wuauclt.exe",
    "musnotification.exe",
    "musnotificationux.exe",
})
RELOGIN_START_MENU_PROCESSES = frozenset({
    "startmenuexperiencehost.exe",
    "explorer.exe",
    "winlogon.exe",
})

# The PC's power button: Windows' sign-in process asks for the power-off on
# behalf of SYSTEM (no user named) with reason 0x500ff ("No title for this
# reason could be found"). The desk recorded exactly that at 06:45 ET on
# 2026-10-05 and 07:16 ET on 2026-10-06, while a Start-menu power-off names
# StartMenuExperienceHost.exe and the signed-in user. The same process and
# reason with Shutdown Type "restart" (2026-09-12 15:21 ET) cannot be the
# power button, which only powers off, so that stays winlogon's own.
RELOGIN_SIGNIN_PROCESS = "winlogon.exe"
RELOGIN_SYSTEM_SID = "S-1-5-18"
RELOGIN_SYSTEM_ACCOUNT = "nt authority\\system"
RELOGIN_POWER_BUTTON_REASON_CODE = 0x500FF

# System 1074's Shutdown Type (param5, English Windows) -> Nova's word.
# Anything else (a localized Windows) is unknown: ``None``.
RELOGIN_SHUTDOWN_TYPES = {
    "restart": "restart",
    "power off": "power_off",
    "shutdown": "shutdown",
}

# Premarket evidence (#14): the unattended NovaMorningCheck run fires at
# 03:55 local (the desk runs on Eastern time). A run whose first line lands in
# this window was started by the scheduler, not by hand.
PREMARKET_CHECK_WINDOW_START = "03:50"
PREMARKET_CHECK_WINDOW_END = "04:05"
PREMARKET_EVIDENCE_DAYS_DEFAULT = 7

# IBC names its log after the weekday it reads from ``wmic``, which Windows 11
# no longer ships -- every log became ``..._.txt`` and each cold start deleted
# the last one, so a week of login history could not exist. IBC keeps an
# inherited DAYOFWEEK when ``wmic`` prints nothing, so Nova sets it on every
# launch it makes.
IBC_DAYOFWEEK_ENV = "DAYOFWEEK"

# This week's login, asked for on Sunday evening (``ibkr/weekly_login.py``).
# The operator's time, "HH:MM" New York time; not set: Nova asks for nothing.
WEEKLY_LOGIN_AT_ENV = "NOVA_WEEKLY_LOGIN_AT"
WEEKLY_LOGIN_FILE = "weekly-login.json"
# IBKR ends every saved login at the start of its week: Sunday 01:00 New York time.
WEEKLY_LOGIN_RESET_HOUR = 1
# The times that can be set, and when Sunday's asking ends: before the Gateway's
# own 11:45 PM restart, which would end a prompt still open.
WEEKLY_LOGIN_EARLIEST_MIN = 8 * 60
WEEKLY_LOGIN_LATEST_MIN = 22 * 60
WEEKLY_LOGIN_END_MIN = 23 * 60 + 30
# Two prompts a Sunday at most, 45 minutes apart: a retry loop got the account's
# logins limited by IBKR twice on 2026-08-20.
WEEKLY_LOGIN_TRIES = 2
WEEKLY_LOGIN_RETRY_SEC = 45 * 60
WEEKLY_LOGIN_TICK_SEC = 60.0
