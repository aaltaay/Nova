# IBC (IB Controller) — local Gateway auto-login

IBC can type username/password into IB Gateway so Nova does not sit on an empty
scanner after a reboot. **Credentials never belong in git.**

**Where the desk stands (checked on the desk PC, 2026-10-09):** IBC **3.24.2**
and Gateway **10.51** (`TWS_MAJOR_VRSN=1051`, build 10.51.1b). The launcher moved
from 1045 to 1051 on 2026-10-06; Gateway 10.45 (build 10.45.1h) is still
installed beside it for rollback. IBC is archived and frozen -- see "IBC is
archived and frozen" below. The Gateway build switch, its checklist and the
rollback are in `docs/live-desk-sync.md`, "5. Switching the Gateway build".

## Prerequisites

1. Install [IBC](https://github.com/IbcAlpha/IBC/releases) somewhere local, e.g.
   `C:\IBC\`. The desk runs **3.24.2**, the last release (the repository was
   archived on 2026-09-01); see "IBC is archived and frozen" for where the zip is
   kept.
2. Install IB Gateway under `C:\Jts\ibgateway\<version>\`. The desk runs `1051`;
   `1045` stays installed for rollback. Both builds share the settings and login
   files in `C:\Jts` (`TWS_SETTINGS_PATH`), not their own folders.
3. Create a secrets directory **outside the repo**:

```text
%USERPROFILE%\.nova\ibc\
  config.ini          # IBC config (Login, Password, TradingMode, …)
  start_gateway.ps1   # optional local launcher (copy from scripts/start_gateway_ibc.ps1.example)
```

## Minimal `config.ini` keys

Use IBC’s sample config as a base. Set at least:

- `IbLoginId` / `IbPassword` — IBC types these into Gateway (local file only)
- `IbLoginIdLive` / `IbLoginIdPaper` — Nova copies the matching one onto `IbLoginId` on a Paper/Live click. Live and paper are different IBKR usernames.
- `TradingMode=live` or `paper` — must match `IBKR_GATEWAY_MODE` in Nova `.env`
- `IbDir` — path to the Gateway install folder
- `AcceptIncomingConnectionAction=accept` (or prompt -- your choice)
- `AutoRestartTime=11:45 PM` -- must be `HH:MM AM/PM` (a bare `23:45` is
  ignored). IBC sets Gateway **Auto restart** (week-long token path), not
  Auto log off, for **both** Live and Paper. Phone 2FA is still required
  after IBKR's own weekly forced re-auth **and after anything that ends the
  Gateway process** -- see "What the saved login survives" below.
- `ReloginAfterSecondFactorAuthenticationTimeout=no` -- an unanswered 2FA
  prompt sits inert instead of IBC auto-retrying (that retry loop hit
  IBKR's own login rate limit twice on 2026-08-20). Use Nova's "Start fresh
  login" CTA to restart the login on purpose.

Never commit `config.ini`. Add to your global gitignore if needed:

```gitignore
**/.nova/ibc/
```

## IBC is archived and frozen

`IbcAlpha/IBC` was archived on 2026-09-01. **3.24.2 (2026-08-21) is the last
release and no 4.0 shipped**, so nobody will patch IBC if IBKR changes the
Gateway login window again. Nova's own launcher
(`%USERPROFILE%\.nova\ibc\StartGateway.bat` and `start_gateway.ps1`) is the only
part of the login path that still gets maintained, and the phone approval stays
manual either way -- never automate the second factor.

- **If a Gateway build breaks IBC**, expect a Gateway that sits at the login form
  while the IBC log shows the window opening and no `Login attempt` line after
  it. The morning check and `py -3 tools\premarket_verify.py relogin` surface a
  morning that needed you; the fallback is to log in by hand, which the phone
  step needs anyway.
- **The fork to watch is `XYUU/IBC` on GitHub.** No migration is decided. Look at
  it when a Gateway change breaks 3.24.2, not before; nothing should be adopted
  from it unreviewed, because IBC holds the account login.
- **Where 3.24.2 is kept** (a copy exists so the desk does not depend on GitHub
  still serving an archived repository's release):
  - the zip: `%USERPROFILE%\.nova\ibc\releases\IBCWin-3.24.2.zip`, 289,800 bytes,
    SHA-256 `ba8e95f61f3c7c252620baef41e550c6aab98f6034179156e11a9a1623fdd892`
    (the hash of the copy on the desk PC, not compared with GitHub's);
  - the unpacked install: `C:\IBC` (its `IBC.jar` is byte-identical to the zip's);
  - the previous release: `C:\IBC-3.24.1-old`, for rolling IBC back;
  - the first copy was downloaded to `%TEMP%\IBCWin-3.24.2.zip`, which Windows
    may clear, so do not treat that one as the keeper.
- **The stock `C:\IBC\StartGateway.bat` is not the desk's launcher.** It is the
  unmodified file from the zip and still reads `TWS_MAJOR_VRSN=1045` and
  `CONFIG=%USERPROFILE%\Documents\IBC\config.ini`. Nova runs the one in
  `.nova\ibc\`; read the Gateway version from that file, not from `C:\IBC`.

## What the saved login survives

The week-long token is not a file you can keep. Gateway writes an
`autorestart` marker only while it restarts **itself** at `AutoRestartTime`,
and the relaunched Gateway consumes it at once; otherwise the login lives only
inside the running process. So:

| Event | Phone login? |
|---|---|
| Gateway's own 11:45 PM restart | No -- IBC logs `autorestart file found ...: authentication will not be required` |
| IBKR's weekly re-auth (Sunday 01:00 ET; felt at that night's 11:45 PM restart) | Yes -- see "The weekly login on Sunday evening" |
| **PC restart or power-off** (Windows Update, the Start menu, the power button, a power cut) | **Yes** |
| Gateway closed, crashed, or killed | Yes |
| Nova's "Start fresh login" | Yes (on purpose) |
| IBC `PAUSE`, then a restart before the Sunday reset | Not proven -- **untested on Windows**; see `docs/live-desk-sync.md`, "Planned restart: IBC PAUSE" |

Every one of those shows `autorestart file not found: full authentication will
be required` in the IBC log. Nova now says which it was:
`py -3 tools/premarket_verify.py relogin` prints one line (a Windows restart,
who asked for it and when you next signed in -- or a fresh Gateway start), the
morning scripts log it as `WHY:` / `why:`, and `/api/diagnostics` puts it at
the front of the "IBC login / 2FA" row while a prompt is open.

On 2026-09-23 Windows Update restarted the desk at 02:29 ET to install an
optional preview update. The 11:45 PM restart had worked; the reboot ended it.
To keep Windows from doing that, see `docs/live-desk-sync.md`, "Keep Windows
from restarting the desk".

## The weekly login on Sunday evening

IBKR ends the saved login once a week. Left alone, the Gateway finds out at its
11:45 PM restart on Sunday and the phone prompt comes in the night. On Monday
2026-12-21 it came at 02:40 and was approved at 10:58, so the desk had no
prices all premarket. A login made on Sunday after 01:00 ET is already the new
week's: the one of Sunday 2026-11-08 lasted through every nightly restart to
the next weekend.

To have Nova ask while you are awake, set a time in `.env` (New York time) and
reload the backend:

```text
NOVA_WEEKLY_LOGIN_AT=19:00
```

At that time on Sunday Nova starts a fresh login, as "Start fresh login" does,
and notifies your phone if you turned the phone's notifications on. Approve it
in IBKR Mobile within three minutes. If you miss it, Nova asks once more 45
minutes later, then leaves it to you: use "Start fresh login" when you are
ready. It does nothing when the Gateway was already started with a fresh login
that Sunday. The desk has no prices from the moment it asks until you approve.
Not set, Nova never asks. Desk diagnostics, "IBC login / 2FA", says the time it
is set to, or that the time cannot be read.

A PC restart after that login still ends it (see the table above).

## Open live / Open paper from Nova

Those buttons start IBC (`%USERPROFILE%\.nova\ibc\start_gateway.ps1`) after
copying `IbLoginIdLive` / `IbLoginIdPaper` onto `IbLoginId`. IBC types
username/password into Gateway. They do **not** start raw `ibgateway.exe` --
that leaves the login form empty and looks like a no-op. If `config.ini` or
the launcher is missing, Nova shows the error instead of opening an empty
login. IBKR Mobile 2FA still needs you.

## Launch

Preferred (after local setup under `%USERPROFILE%\.nova\ibc\`):

```powershell
# Edit credentials once:
notepad $env:USERPROFILE\.nova\ibc\config.ini

# Then:
& "$env:USERPROFILE\.nova\ibc\start_gateway.ps1"
```

Use the **local** `StartGateway.bat` in `.nova\ibc\` (not stock `C:\IBC\StartGateway.bat`).

**IBC log names on Windows 11.** IBC names its log after the weekday it reads
from `wmic` (`C:\IBC\scripts\getDayOfWeek.bat`), and Windows 11 no longer
ships `wmic`. The name became `IBC-<ibc version>_GATEWAY-<gateway>_.txt` (it was
`IBC-3.24.1_GATEWAY-1045_.txt`), and each cold
start deleted it, so no login history outlived the day. IBC keeps an inherited
`DAYOFWEEK` when `wmic` prints nothing, so both Nova launchers
(`Start-NovaDaily.ps1` and `POST /api/ibkr/launch-gateway`) set it; the logs
are `..._MONDAY.txt` ... `..._SUNDAY.txt` again. A Gateway you start by hand
outside Nova still writes `_.txt`. The name carries both versions, so logs from
before 2026-10-06 are `IBC-3.24.1_GATEWAY-1045_*` and the current ones
`IBC-3.24.2_GATEWAY-1051_*`; Nova reads them by the `IBC-*.txt` pattern and the
`Starting IBC version <any>` banner, so a version change needs no tool change.
Stock IBC defaults to `Documents\IBC\config.ini` and an outdated `TWS_MAJOR_VRSN`.
The Nova wrapper sets `CONFIG`, `TWS_MAJOR_VRSN=1051`, `TRADING_MODE=live` (match `.env`;
the paper Gateway on 4002 is legacy, by hand only -- ADR 020), and `TWOFA_TIMEOUT_ACTION=restart`.

Optional template in-repo: `scripts/start_gateway_ibc.ps1.example`.

## Nova behavior after IBC

1. Wait until API port listens (`4001` live / `4002` paper).
2. Confirm `GET http://127.0.0.1:8000/api/ibkr/status` → `"connected": true`.
3. Run `.\scripts\smoke_check.ps1`.

**2FA:** IBC may fill username/password. IBKR Mobile still requires *you*.
Agents must warn loudly and must not store passwords in the chat or the repo
(see `.cursor/rules/ibkr-gateway-login-warning.mdc`). Both Live and Paper IBC
use `AutoRestartTime` (week-long token, no daily cold 2FA) -- see
PROBLEM_LOG 2026-08-25: a live 2FA prompt approved more than
`SecondFactorAuthenticationTimeout` (180s) after Log In is silently
discarded by IBC and re-tried, and Nova's nightly logoff used to guarantee
that window was missed every morning. A routine door launch/attach never
clears the `jts.ini` `Restart=OK` token that makes this possible. Only the
explicit "Start fresh login" recovery (`force_fresh_login=true` on
`POST /api/ibkr/launch-gateway`, offered by the UI when
`GET /api/ibkr/status` reports `second_factor_stale: true`) clears it and
forces a genuinely new login/2FA. Set local `config.ini`
`ReloginAfterSecondFactorAuthenticationTimeout=no` so an unattended stale
prompt sits inert instead of retry-looping into IBKR's own login rate limit
(it hit that limit twice on 2026-08-20).

## Switching Paper ↔ Live from Nova's UI

The Stock View header's **Paper / Live** capsule switches which Gateway **port**
Nova dials (`IBKR_GATEWAY_MODE` -> 4002 paper / 4001 live, persisted to `.env`) and
reconnects. One IBC install is one Gateway window. The switch does **not**
arm live spend:

1. Click Live/Paper in Nova -> confirm -> Nova attaches to that port. If that
   Gateway is already logged in, it is **not** closed and 2FA is **not** asked
   again. If it is not running, Nova stops both 4001/4002 listeners, then IBC
   starts that door on its existing week-long `AutoRestartTime` token -- no
   2FA in the common case. IBKR's own mandatory weekly re-auth (or an
   explicit "Start fresh login") is what shows IBKR Mobile / SECOND FACTOR.
2. One Gateway process is still one IB account. Fast flipping without 2FA
   only works when the target port is already listening. A second IBC +
   `IbDir` would be needed to keep both logged in at once.
3. If the live port answers but the logged-in account is actually paper
   (`DU…`/`DF…`), Nova disconnects and refuses rather than pretending Live.
4. Live spend (`IBKR_LIVE_TRADING_CONFIRMED`) is a **separate** key — the switch
   never sets it. Orders stay `locked_live_unconfirmed` until you arm it in `.env`.

See `backend/ibkr/client.py::request_gateway_mode` and
`POST /api/ibkr/gateway-mode`.

## Gateway green ≠ Nova connected

IB Gateway can show farms ON / “API connected” while Nova stays **Disconnected**
when the wrong local API port is listening:

| Nova `IBKR_GATEWAY_MODE` | Listening port | Result |
|---|---|---|
| `live` | 4002 paper only | No heal by default -- the paper Gateway is legacy (read-only beside a live login, no tape; ADR 020). Stay disconnected, log into live. `IBKR_PAPER_GATEWAY_FALLBACK=true` opts back in. |
| `paper` | 4001 live only | Follow-Gateway heal → live (refuse, or timeout/probe when preferred dark) |
| either | preferred still listening, connect times out | No heal (wedged / Error 326) — auth backoff |
| either | both down | Stay disconnected — loud-warn login blocker |

Account kind must match the mode being established after heal. Spend gates
(`IBKR_ORDERS_ENABLED` / `IBKR_LIVE_TRADING_CONFIRMED`) are never auto-unlocked.
Healed mode is persisted to `.env` so the next dial matches today's Gateway.

`GET /api/ibkr/status` exposes `preferred_port`, `preferred_port_reachable`,
`alternate_port_reachable`, and `disconnect_hint` (e.g.
`paper_port_refused_live_listening`) while reconnect / heal is in flight.

After pulling a build that adds `POST /api/ibkr/gateway-mode`, **restart the
Nova API** (stale uvicorn returns 404; the capsule then says “Restart Nova API”).
Smoke: open `http://127.0.0.1:8000/openapi.json` and confirm `/api/ibkr/gateway-mode`.

## Daily auto-start (pre-04:00 ET)

Gappers only hydrate 04:00-09:30 ET (ADR 008). Default `Install-NovaDailyTask.ps1`
registers:

- **03:40** local -- `Start-NovaDaily.ps1` (Gateway + API + UI)
- **03:55** local -- `Invoke-NovaMorningCheck.ps1` (ports, health, IBKR session,
  gappers `feed_error`/`table_state`, loop lag). A failed leg POSTs
  `/api/alerts/system-event` (Discord/Telegram if configured). If the API is
  down it falls back to a direct Discord/webhook POST from `alerts_channels.json`.
- **06:00** local -- backstop start
- AtLogon + session unlock -- wake-from-sleep backstop

The daily times are saved as local time with no UTC offset, so they keep their
clock time when daylight saving changes (`scripts/NovaTaskTrigger.ps1`, #14).
Tasks registered before 2026-11-16 carry the summer offset and run an hour
early in winter: run `Install-NovaDailyTask.ps1` once to fix them. A port
counts as open when Windows lists it or it accepts a connection
(`scripts/NovaPortProbe.ps1`): the listing alone missed the Gateway's 4001.

```powershell
# Register all of the above (machine should be on Eastern Time)
.\scripts\Install-NovaDailyTask.ps1

# Or only 6am / only logon:
.\scripts\Install-NovaDailyTask.ps1 -Trigger Daily -AtTime 06:00
.\scripts\Install-NovaDailyTask.ps1 -Trigger AtLogon

# Run once now (no scheduler):
.\scripts\Start-NovaDaily.ps1
.\scripts\Invoke-NovaMorningCheck.ps1
# or double-click: scripts/windows/Start Nova Daily.bat

# Remove both NovaDailyStart and NovaMorningCheck:
.\scripts\Install-NovaDailyTask.ps1 -Unregister
```

`Start-NovaDaily.ps1` is idempotent (skips healthy API/UI/Gateway). Logs:
`backend/logs/daily-start.log` and `backend/logs/morning-check.log`.
Both tasks register at Normal priority (task priority 4), and `Start-NovaDaily.ps1`
raises its own CPU, I/O and memory priority to Normal before it launches IBC. IBC
relaunches every Gateway from the loop it starts, so a below-normal start would
stay with the Gateway until IBC itself restarts. That happened from 2026-09-28 to
10-01, under Task Scheduler's default priority 7.
`scripts\Repair-NovaPriority.ps1` shows what each process runs at; `-Apply`
raises them in place.
With the week-long `AutoRestartTime` token on both doors, a routine 03:40
start should NOT need IBKR Mobile 2FA most mornings -- only IBKR's own
mandatory weekly re-auth does, **provided the Gateway ran all night**. A PC
restart overnight costs a phone login (see "What the saved login survives"). If the prompt sits unanswered past 180s, it
goes stale (see PROBLEM_LOG 2026-08-25); use Nova's "Start fresh login" CTA
rather than approving a dead prompt.

If the PC is asleep at 03:40, enable wake timers in Windows power settings
or rely on the AtLogon / session-unlock triggers when you unlock.

The tasks use the Interactive logon type: they run only while you are signed
in to Windows. After a restart, Windows waits at the sign-in screen and
**nothing runs** -- no 03:40 start, no 03:55 check, no alert -- until someone
signs in. (The Gateway is a desktop window, so running the tasks without a
session would not help; and it would still need your phone after a restart.)

`AutoRestartTime` in `%USERPROFILE%\.nova\ibc\config.ini` must be `11:45 PM`
(AM/PM). A bare `23:45` is ignored by IBC.

## Related

- `docs/live-desk-sync.md` -- cold-restarting the Gateway, switching the Gateway build (checklist and rollback), IBC `PAUSE` for planned restarts
- `scripts/start_gateway_ibc.ps1.example` -- template launcher (no secrets)
- `scripts/Start-NovaDaily.ps1` / `Install-NovaDailyTask.ps1` -- morning auto-start
- `scripts/Invoke-NovaMorningCheck.ps1` -- pre-open self-check + loud alert
- `scripts/smoke_check.ps1` -- post-login API smoke
- `tools/premarket_verify.py` -- #14 evidence; `relogin` says why the Gateway last needed your phone
- `IBKR_GATEWAY_MODE` / `IBKR_LIVE_PORT` / `IBKR_PAPER_PORT` in `.env`
- `.cursor/rules/ibkr-gateway-login-warning.mdc` -- loud-warn vs bidirectional self-heal
