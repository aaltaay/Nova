# Data schema: Execution, arming and account identity

Part of `AGENTS.md` §3 (Data Schema), which indexes every file in this folder. Owners: backend/execution/, backend/ibkr/safety.py, backend/kill_switch/. Same law as the constitution: a wire or persisted shape changes here first, in the same commit as the code (Invariants #1 and #5).

## Who may arm the desk (ADR 018 amendment, operator decision 2026-09-23)

`POST /api/ibkr/arm` takes `{armed: boolean, pin?: string, actor?: "operator" | "bot"}`
(`actor` defaults to `operator` and is a label, never a permission). `armed: false`
always succeeds. `armed: true` on Live needs the operator's PIN, checked by
`ibkr/arm_pin.py` against `NOVA_LIVE_ARM_PIN_HASH` in `.env`
(`pbkdf2_sha256$<iterations>$<salt hex>$<hash hex>`, written by
`tools/set_live_arm_pin.py`; re-read on each check, so no restart). Paper and Sim
arm with no PIN. A refusal is `403 {detail, code}` with `code` one of
`ARM_PIN_REQUIRED | ARM_PIN_NOT_SET | ARM_PIN_INVALID | ARM_PIN_LOCKED`
(`ARM_PIN_MAX_FAILURES` wrong PINs in a row lock Live arming for
`ARM_PIN_LOCKOUT_SEC`). `/api/ibkr/status` and the reply add `arm_requires_pin:
boolean` (the desk's venue needs the PIN), `live_arm_pin_set: boolean` and
`armed_by: "operator" | "bot" | null`; `armed` is true only on the venue the latch
was armed on. The PIN is never in the repository or the frontend. Locking the
padlock -- by anyone -- leaves the bot's Activate and Bot switch as they are (operator decision 2026-10-16; until
then it cleared them): while it is locked no order is placed, a bot's included (`bot.md`, "The Bot switch").
Under ADR 072 the brain arms Paper or Sim as `actor: "bot"`, as Claude's seat does (`agent-trader.md`, `POST /arm`):
never Live, and never over a padlock the operator locked. Its switch On (`traders.md`) is not arming.

## Account identity on `/api/ibkr/status` (operator ask, 2026-09-21)

`account_id: string | null` is the first IBKR managed account of the connected
session (`DU…` paper, `U…` live) and `account_ids: string[]` all of them; both
are empty while disconnected. They name *what Nova is logged into*, next to
`broker_account_kind`; the header shows the id beside Cash / Margin. IBKR's API
never exposes the login username, so the account id is the identity Nova can
state truthfully.

`enabled: bool` is `IBKR_ENABLED` as this process has it. In the seconds after
an API start, before the IBKR dialer's first pass has read it, the `.env` value
answers -- a client that has not started yet is not a disabled one (operator
report, 2026-10-11: a Live click 16 s after a restart answered "IBKR_ENABLED is
not set" on a desk whose `.env` had it on). In that window
`POST /api/ibkr/gateway-mode` adds `starting: true` and touches no Gateway,
because the dialer's first pass is about to dial the saved door: asking for that
door answers `ok: true`, `launch_action: "noop"`; asking for the other door
answers `ok: false` with "IBKR is still starting -- switch to <door> again in a
few seconds."

## Orders refuse a stale view; the market path stays real time (ADR 045, operator report 2026-10-05)

"If it lags, then we cannot place an order." At 08:30:25 ET the operator sold APUS at a 6.58 bid their Level 2
had shown since 08:30:18-21 (Nova's own book was 6.50 x 6.55 by then; Time & Sales showed 08:30:20 as newest);
the order reached the backend 2-3 s after the click and rested above the market.

- **Versions** (owner `market_view/versions.py`, memory only). Each symbol's Level 2 book (`book`) and quote
  (`quote`) has a version: `seq` (an integer, +1 per change, never reset while the process runs) and `at`
  (epoch seconds when Nova applied it), with the last `MARKET_VIEW_HISTORY_KEEP` versions kept so the gate can
  tell when any `seq` it is shown was replaced.
- **Level 2** (`/ws/ibkr/depth/{symbol}`). Each viewer holds the newest book only, never a backlog, plus a
  short FIFO of control frames; the IB thread wakes the socket's loop thread-safely, once per burst. A book is
  pushed only when its rows changed (an L1 tick or a print on the same contract no longer re-sends it).
  - `{"type": "subscribed", "symbol", "instance"}` -- `instance` is the backend process (`/api/health`
    `instance_id`).
  - `{"type": "book", "symbol", "data": {bids, asks, l1_fallback}, "seq", "at", "sent"}` -- `data` unchanged.
  - `{"type": "beat", "symbol", "seq", "at", "now"}` every `MARKET_VIEW_BEAT_SEC` (0.25) without a book frame:
    the line's newest version (`seq` 0 and `at` null before its first book) as of `now`. It replaces the
    15 s `ping`. `first_book` (amendment 2026-10-27, #913): `null` while the line has delivered a book with a
    row since its request (always `null` on a Sim desk off the live edge, and for a replay slot), else
    `{since, state, overdue, text}` -- `since` epoch seconds of the request, `state` `"waiting"` (within
    `MARKET_VIEW_FIRST_BOOK_WAIT_SEC`, 5), `"unanswered"` (IBKR has not answered it), `"granted"` (IBKR
    granted it but sent no rows), `"refused"` (IBKR refused it; the line is being let go) or `"l1_waiting"`
    (the Level 1 fallback has no bid or ask), `overdue`
    true past the wait, and `text` the ladder's words. Absent from an older backend.
- **Time & Sales** (`/ws/ibkr/tape/{symbol}`). Each viewer's prints wait in a thread-safe FIFO
  (`IBKR_TAPE_QUEUE_MAXSIZE`, oldest dropped and counted in `tape.viewer_dropped`) with the same wake-up; two or
  more waiting prints go as one `{"type": "prints", "symbol", "items": [print...], "sent"}` frame, a single one
  as the `print` frame it was.
  - **`seq` on a live print** (operator report 2026-11-17: the phone's tape "was not moving"). Each live print
    carries `seq: integer`, its place in this backend's tape (`ibkr/tape_stream.py`): it starts at the process's
    start in epoch ms and rises by one per print, so a print of a later process is always above an earlier one's.
    A Sim replay's prints carry none.
  - **The prints the PC already holds** (`routes/tape_recent.py`). A socket opened with `?recent=<n>` (1 to
    `TAPE_RECENT_MAX`, 200) on a desk that is not replaying gets, right after `subscribed`, one `{"type": "prints",
    "symbol", "items": [print...], "sent", "recent": true}` frame: the newest *n* prints of the line's own
    stretch (received since the line last opened, `tape_recording.producer_status().line_since`; an older print
    is never sent, since the gap before it would not show), oldest first. With `&after=<seq>` it is instead every
    such print above that `seq` (the newest `TAPE_RECENT_MAX` of them): what a socket that dropped did not get.
    The snapshot is taken with the socket's queue, with no wait between, so no print is in both and none is in
    neither. No frame when there is nothing to send. A `recent` frame is for the rows only: the pane's 10-second
    candle and the heat map take live prints, as before. Asked for by the phone (`useIbkrTape`'s `recent`); the
    desk's panes do not ask.
  - **What each socket was sent** is logged when it closes (`routes/ws_delivery.py`, INFO): the stock, the
    client's address, `front`, how long it was open, how many prints (or books) it was sent and the last one's
    time. Level 2's socket logs the same. Memory and the log only.
- **Quote** (`/ws/ticker/{symbol}`): `trade_update` adds `seq` and `at`, the symbol's quote version. Off the live edge on a Sim desk (`sim.mode.is_replay_desk()`), live `stream` and `snapshot` `trade_update` publication and quote-version bumps are suppressed in `ibkr/ticks_handler.py`, `ibkr/reprice.py` and `market_view/quote_push.py` (including a producer-supplied sequence or a pending live frame queued before leaving the live edge, which is unbumped so `QUOTE` never diverges from the socket), while recorded `source: "sim"` updates advance `QUOTE` and reach the socket (#867). Live feed ingestion, scanner listeners and recording continue.
- **The view an order carries.** `POST /api/ibkr/order` and `PATCH /api/ibkr/order/{id}` accept `view:
  {schema_version: 1, symbol, action_wall_ms, instance: string | null, book: {seq, at, bid, ask} | null, quote:
  {seq, at, price} | null, desk: {silent_ms, transit_ms, undrawn_ms} | null}` -- when the operator acted
  (epoch ms), the Level 2 book and the quote the screen showed (null when it showed none), and the desk's own
  measures at that moment. The desk attaches it to every order it sends (`ibkr/placeOrder.ts`).
- **The gate** (owner `market_view/gate.py`; constants `constants_market_view.py`). For a `manual` place,
  bracket or replace that came through those routes (it carries `client_timing`) and opens a position (a close
  is never refused, below), the execution door refuses,
  after the duplicate-key replay and before anything is validated or sent, HTTP 200 `{ok: false, reason_code,
  error}` like its other refusals:
  - `VIEW_STALE`: the book or quote the screen showed had been replaced for more than `ORDER_VIEW_MAX_LAG_MS`
    (500) at `action_wall_ms` (`lag = action - at(seq + 1)`), a `seq` older than the kept history, a `seq` past
    the newest, or an `instance` that is not this process;
  - `ORDER_LATE`: the door saw it more than `ORDER_MAX_ARRIVAL_MS` (500) after `action_wall_ms`, or the broker
    send would leave more than `ORDER_MAX_SEND_MS` (750) after it -- checked again just before the send, and
    on Live by the IB loop as it sends (`gate.send_deadline`, below);
  - `FEED_STALE`: an IBKR feed gap is open or settling (`ibkr/feed_pulse`), or the IB loop is stalled now for
    more than `ORDER_MAX_IB_STALL_MS` (500) (`perf/stall_watch.stalled_ms`) -- never on a Sim desk off the live
    edge, whose market is the replay;
  - `TAPE_STALE` (amendment 2026-10-14, GENK order #255): the symbol's Time & Sales is behind -- Nova
    holds an AllLast line for it on this IBKR session, the symbol is not halted, and its Level 1 line reported a
    trade (IBKR's Last Timestamp or RTVolume time) at least `TAPE_DEAD_L1_LEAD_SEC` (3) after the line's last
    print by IBKR's second (or after the line opened), and it has stayed so for `TAPE_PRINT_WAIT_SEC` (2)
    (`ibkr.tape_silence.behind`; amendment 2026-11-06).
    No line, no judgment; never on a Sim desk off the live edge;
  - `BOOK_WAITING` (amendment 2026-10-27, #913, operator option 1): Nova holds a live IBKR Level 2 line for the
    symbol (depth or its Level 1 fallback, whoever asked for it) that has not delivered a book with a row since
    that request (`ibkr.depth.first_book.waiting`). A new request, retry or reconnect starts again. No line, no
    judgment (the quote path above applies); never on a Sim desk off the live edge. Past
    `MARKET_VIEW_FIRST_BOOK_WAIT_SEC` (5) its words say whether IBKR has not answered or granted the line
    without rows, and the log says so once per request; nothing is cancelled or freed;
  - `VIEW_MISSING`: no `view` (an older desk).

  `FEED_STALE`, `BOOK_WAITING` and `TAPE_STALE` are one function, `market_view.gate.desk_lock(symbol)` -> `{code, text} | null`:
  the door refuses with its `text` + " Nothing was sent.", and the same answer is
  `GET /api/market-view/gate?symbol=` -> `{schema_version: 1, symbol, locked: boolean, code: string | null,
  text: string | null, checked_at}` and the Time & Sales socket's `gate` (market-data.md), so the ticket's lock
  says what the door would ("one funnel", operator 2026-10-14).

  **A close is never refused for lag (amendment 2026-11-06):** a SELL without `short_entry`, a BUY covering a
  short and a replace of a working order that closes (`gate.closes`; unknown is not a close). A Live replace
  reads the working order itself, so a bracket's stop and target count. Its verdict is `close` with the `code`
  it would have been refused under, and it has no send deadline.

  The protective sources (`flatten`, `kill`, `cancel_working`), cancels and every command without
  `client_timing` (the bot, stock modes, the loss limit's Auto sell) are exempt. The arithmetic mixes the desk's and the
  backend's wall clocks, sound because the backend binds 127.0.0.1; an action more than 1 s in the backend's
  future is `VIEW_STALE` ("the clocks disagree"). The execution row's payload keeps `view` and `view_check:
  {schema_version: 1, verdict: "ok" | "refused" | "close" | "exempt" | "missing", code, arrival_ms, book_lag_ms,
  quote_lag_ms, feed_gap: boolean | null (null on a replay desk), ib_stall_ms, tape_missing_since: number | null, book_waiting_since: number | null}`
  (`tape_missing_since`: epoch seconds the symbol's tape stopped keeping up, when it had; absent on rows before
  2026-10-14; `book_waiting_since`: epoch seconds the symbol's live Level 2 request was made, while it had no
  first book, absent on rows before 2026-10-27).
- **The desk locks first** (owner `frontend/src/market_view/`). A symbol's view is stale while its Level 2 has
  had no frame or beat for `VIEW_SILENT_LOCK_MS` (750), a frame took more than `VIEW_TRANSIT_LOCK_MS` (500)
  from `sent` to arrival, or a received book has not been drawn for `VIEW_UNDRAWN_LOCK_MS` (500). Then Place,
  the quick bar's and the hotkeys' priced actions and Fill now are locked with the reason (`data-why`) for a new
  buy or short; a sell, a cover (`market_view.orderCloses`, hotkeys `actionCloses`), Flatten and cancels never
  are. No age readout: locked or live.
  - **No Level 2 is not "behind"** (operator decision 2026-10-13, #913: lock, with the true reason). A Level 2
    IBKR refused or ended (the socket's `error`) locks the symbol's orders at once and steadily, until a book
    arrives: "No Level 2 for VLO: <IBKR's reason> New buys and shorts wait until a Level 2 is live. Sells,
    covers, Flatten and cancels still work.", on a button reading "No Level 2 · locked". A retry's `subscribed` does not open it.
    On 2026-10-13 a refused line read "Market view behind · locked" and flipped open and locked every 1.2 s.
  - **No book yet is not live** (operator decision 2026-10-27, #913 option 1). After each `subscribed` the
    symbol's orders lock until a `book` frame arrives or a `beat` carries `first_book: null`: "No book yet on
    BKYI's Level 2. <the beat's `first_book.text`, once known> New buys and shorts wait until its first book
    arrives. Sells, covers, Flatten and cancels still work.", on a button reading "Waiting for Level 2 · locked" (the backend's `BOOK_WAITING` `gate` reads
    the same). Heartbeats and repeated `subscribed` frames never open it. The ladder's empty message shows the
    beat's `first_book.text` once `overdue`.
  - **The backend's own lock** (amendment 2026-10-14). The Time & Sales socket's `gate` (`{code, text}` or
    `null`, on every ping and as a `gate` frame when it changes) locks the symbol's orders with the door's words,
    Level 2 or not, on a button reading "Time & Sales behind · locked" (`TAPE_STALE`) or "Nova behind the market
    · locked" (`FEED_STALE`); the socket closing forgets it (the door still judges). `TAPE_STALE` joins the
    desk's refusal codes.
  - **Every flip is in the backend log** (owner `routes/market_view_lock.py`; desk `market_view/lockReport.ts`).
    `POST /api/market-view/lock` `{schema_version: 1, symbol, locked: boolean, reason: string | null (at most
    600 characters), locked_for_ms: integer | null}` -> `{ok: true}`, one log line per flip (`nova.order_lock`:
    `order lock ON  VLO -- <reason>` / `order lock OFF VLO -- open again after 3.2 s`). Log only: nothing is
    stored and the gate above is unchanged. The sample desk sends none.
- **The Live send awaits the IB loop, and goes out once or never** (#725; owners `ibkr/send_hop.py`,
  `execution/live_send.py`). A Live place, replace or bracket runs its whole `ibkr.orders` call on the IB loop
  while the socket loop keeps serving every socket (`call_on_ib` blocked it for as long as the IB loop was busy,
  up to 15 s). One lock both loops take decides whether it went out:
  - the IB loop starts a send only while its caller still waits;
  - a caller that gives up marks a send not yet started abandoned, and it is never sent: refused
    `IB_LOOP_WEDGED` after `IBKR_SEND_HOP_TIMEOUT_SEC` (15), or `ORDER_LATE` past the desk order's deadline,
    which the IB loop enforces as it sends and at which the caller stops waiting;
  - a send already running reached IBKR and is awaited to its end. One that has not finished within
    `IBKR_SEND_RUNNING_GRACE_SEC` (30) is `SEND_UNKNOWN`: Nova says it cannot tell.

  The order's watch is registered in the IB-loop callback that placed it, and the order id joins its in-flight
  commitment there, so no status can arrive unheard and a fill heard first still frees the shares.
  `OrderWatch`'s ack and fill wake their waiter from any thread at once (an `asyncio.Event` set from the IB
  thread is not thread-safe and woke nothing). IBKR's order events are wired at READY on the IB loop
  (`ibkr/session_usable.py`); the order path's own wiring awaits too and refuses `IB_LOOP_WEDGED` past
  `IBKR_ORDER_EVENTS_WIRE_TIMEOUT_SEC` (5).
- **Nothing slow on the socket loop.** `ibkr/gateway_process.py` reads Windows' process list and listening
  ports in-process (no `tasklist`; the Gateway is the `java.exe` IBC launches, or an `ibgateway*` / `tws*`
  image); `paths.cache_dir()` / `log_dir()` create their folder once; the Closed blotter's place overlay is
  read again only after the ledger is written (`execution/place_overlay.py`); the IBC log and the gateway trail are re-read only when
  their file changed; a Time & Sales subscribe warms its 10-second bars off the loop.
- **Priority** (owner `process_priority/`, Windows only). The backend raises itself to Above Normal, opts out
  of Windows power throttling and keeps normal memory and I/O priority at start and every
  `PROCESS_PRIORITY_RECHECK_SEC` (2); its IB and socket loop threads run Above Normal; it keeps IB Gateway's
  process at Above Normal and IBC's launch loop, whose relaunch the Gateway inherits, at Normal. Nothing is lowered; a priority found lowered is raised and
  logged. `/api/diagnostics` adds the `process_priority` row (group `process`), `evidence: {processes: [{role:
  "api" | "gateway" | "ibc_loop", pid, name, priority, raised, error}]}`. The desk's Electron main raises its
  own and its desk windows' processes (`frontend/electron/processPriority.mjs`).
- **Freezes** (owner `perf/freeze_watch.py`). A C-level watchdog (`faulthandler`) re-armed every 0.5 s dumps
  every thread's stack when the process stops for `PERF_FREEZE_DUMP_SEC` (2), to
  `<cache_dir>/perf/freezes/YYYY-MM-DD.txt`, and `freezes.jsonl` beside it logs `{schema_version: 1, armed_at,
  noticed_at, frozen_sec, file, offset}` per dump. `/api/diagnostics` adds `perf_freezes` (group
  `performance`). Perf samples' `process` adds `page_faults` (in the interval) and `working_set_mb`, and `gc`
  adds `pause_ms_by_gen` and `max_pause_ms_by_gen`.

## Execution command (ADR 007 — sole broker mutation entry)

All buy/sell/cancel/replace requests enter `execution.service.execute` with:

```json
{
  "operation": "place | bracket | cancel | replace | exit_oco",
  "idempotency_key": "stable-client-or-ticket-key",
  "source": "manual | kill | cancel_working | flatten | benchmark | bot",
  "symbol": "AAPL",
  "side": "BUY",
  "qty": 1,
 "order_type": "MKT | LMT | STP | STP LMT | TRAIL",
 "limit_price": null,
 "stop_price": null,
 "target_price": null,
 "target2_price": null,
 "target1_qty": null,
 "entry_price": null,
 "order_id": null,
 "short_entry": false,
 "tif": "DAY | GTC",
 "good_for_sec": null,
 "outside_rth": false,
 "intent": null,
 "expected_venue": null,
 "origin": null
}
```

**Who sent it** (operator report 2026-10-01: "Could you see who sold here? I don't remember selling it." -- the Paper bot trip sold 100 ACN, and the row read like any other market sell, because the ticket's Flatten, the header's KILL, the loss breakers of then and the bot's own last-resort exit all send source `flatten`). `origin` names which part of Nova sent an order, one of `constants_nova_os.EXECUTION_ORIGINS`: `ticket_flatten` (the ticket's, quick bar's or a hotkey's Flatten), `emergency_kill` (`POST /api/ibkr/flatten-account`, the header's KILL), `bot_trip` / `all_stop` (the retired loss breakers' flatten: rows from before ADR 056 only; nothing sends them now), `loss_limit` (ADR 056: the daily loss limit's Auto sell), `bot` (Nova's bot: entry, exits, last-resort close), `auto_entry`, `approve` (Who trades the stock), `bot_api` (the localhost bot API), `nova_exit` (Nova takes the exit), `day_cover` / `margin_call` (ADR 048: Nova's own closes on Paper and Sim) `live_trader` (ADR 055: the Live Trader bot's entries, adds and closes on Paper), `claude` (ADR 068: Claude's seat, its entries, stop moves, closes and cancels, Paper only -- `venue_door` refuses any `claude` send while the desk is not on Paper; `agent-trader.md`) and `close_bots` (ADR 069: your Close on a bots' row of the Account page, the bots' shares in one stock on Paper); `null` for the operator's own ticket. A label, never a permission -- with one exception: a `cancel_working` cancel or `flatten` place stamped `day_cover` / `margin_call` / `loss_limit` -- or `live_trader`, on Paper and Sim only (ADR 055; a `live_trader` close never goes to Live) -- may name the venue that holds the position (on Live only the day cover's market BUY and the loss limit's Auto sell, each with `intent: "flatten"` checked against IBKR's own position, ADR 056) (`target_venue`, "Short selling" above). Only Nova's own code sets an origin; no HTTP caller can. The execution record's payload keeps it, a practice order row (Paper / Sim, working and closed, every bracket leg) carries it as `order_origin` beside `order_source`, and a Live row -- working (`GET /api/ibkr/orders`) or closed (`execution/closed_blotter.py`) -- takes both from today's execution row for this desk that sent it (`execution/sent_by.py`, #677: by permId, else order id, the symbols agreeing; a bracket's exit legs share their entry's sender, so a closed leg reads Nova's, not "Outside Nova"); a Live row no execution row claims carries neither. A row placed before 2026-10-01 has `order_origin: null`: a `flatten` there could be any of the five, and the desk says so rather than guessing. The Working and Closed order tables add a **Sent by** column (`frontend/src/ibkr/orderSentBy.ts`: You, You · Flatten, KILL, Bot trip, All-stop, Bot, Auto-entry, Approve, Bot API, Nova exit, Day cover, Margin call, Live Trader, Outside Nova; a breaker's, KILL's, the day cover's or a margin call's in amber), its reason on hover; a layout saved before it gets the column where the defaults put it (after Status), not off the far edge.

**Origins under ADR 072 (three traders, `traders.md`).** Built in batch 3: `takeover` is in the origins; the cancels
it names are the practice broker's own, made inside the placement or the switch's Off (source `cancel_working`, code
`TAKEOVER`, never a second send through the door), and `venue_door` refuses any `brain` send to Live beside
`claude`'s. The door refuses a new order stamped `claude` or `brain` while its switch is Off (`TRADER_OFF`), and a
short entry stamped either at any time (`TRADER_LONG_ONLY`, ADR 072 Amendment 6). Built
with the brain's door (`bot.md`): `brain` is in the origins: the
brain's entries, stop moves, closes and cancels through its door, on Paper (its Sim door is still to come) -- `venue_door` refuses any
`brain` send to Live, as it does `claude`'s ("Neither Claude nor the brain trades Live."). `loss_limit_claude` and
`loss_limit_brain` are a trader's loss line's Auto sell (`loss-limit.md`, "Four lines"), and `takeover` the cancels a
switch turned Off makes and the cancels of a trader's resting exits before your close of a handed position. Nothing
sends `bot`, `auto_entry`, `bot_api`, `live_trader` or `close_bots` again; their rows keep their labels and read as
Earlier bots. Sent by adds "The brain", "Loss limit · Claude", "Loss limit · The brain" and "Takeover". The owner
refusals at the door (`OWNERS_TRADERS_STOCK`, `OWNERS_TRADER_ON`, `OWNERS_BUDGET`) are in `traders.md`.

**A trader's stop raise** (ADR 072 Amendment 3; owner `execution/stop_raise.py`). While the desk is on Live or Sim,
Claude and the brain open nothing, and their open Paper trade keeps its exits. One more send of theirs may name
Paper whatever the desk shows, beside their closes and cancels: `{operation: "replace", source: "cancel_working",
origin: "claude" | "brain", order_id, stop_price, target_venue: "paper"}` with no `limit_price` and no
`resize_qty`. It is a protective source, so it goes while the desk is disarmed, as a close does. The door refuses
it `TARGET_VENUE_REFUSED`, in words, unless all of these hold on Paper's own book: the order is working; it is that
trader's own (`order_origin`) resting stop leg, a SELL; its stock is not handed to you; and the new `stop_price` is
above the stop it replaces. Paper's book unread is a refusal, never a pass. Named to Live or Sim it is refused like
any other send of theirs. Anything else shaped like it (another origin, a limit price, a new size) is not a stop
raise and meets the rule above: only the kill switch's cancels and Nova's own closes name a venue.

**Built: retired senders are refused (ADR 072, `execution/retired_senders.py`).** Since the bots retired, the door
refuses `BOTS_RETIRED`, in words and before anything is sent, a `place` / `bracket` / `replace` / `exit_oco` whose
`origin` is `bot`, `auto_entry`, `approve`, `bot_api`, `nova_exit` or `live_trader`, or whose `source` is `bot` with
an origin other than `claude`. A `cancel` and a protective source (`flatten`, `kill`, `cancel_working`) always go. This
is the one place an origin is read as more than a label besides `target_venue` above (`bot.md`, "Built: the bots
retire").

**Prices follow the listed tick (Reg NMS Rule 612):** a cent at $1.00 and over, a hundredth of a cent under it, so a stock under $1 takes up to four decimals. `limit_price`, `stop_price` and the bracket legs carry them unrounded, and IBKR refuses a price off the tick (Error 110). The ticket, the hotkeys and every desk price read the rule from `frontend/src/utils/priceTick.ts`; a trail amount takes the stock's tick, not its own size.

`STP LMT` requires both `limit_price` and `stop_price`. `TRAIL` uses `stop_price` as the IBKR trail dollar amount (`auxPrice`); trail percent is not a ticket field. `tif` defaults to `DAY` (`IBKR_ORDER_TIF_DEFAULT`), so a caller that omits it is unchanged; anything outside `DAY | GTC` is refused `TIF_INVALID`. `place` and every `bracket` leg carry `tif` and `outside_rth`; `replace` keeps the working order's own TIF. **Market orders need regular hours** (operator decision, 2026-09-21): a `MKT` place from a non-protective source is refused `MKT_OUTSIDE_RTH` ("use a limit at the ask") whenever the venue's clock is outside weekday 09:30-16:00 ET, NYSE holidays excluded -- no US exchange takes an unpriced order then and IBKR would hold it until the next open (Warning 399) while ignoring `outsideRth` on it (Warning 2109). The clock is the venue's (the replay playhead on Sim). Owner `execution/session_gate.py`; the practice broker repeats the check (`practice/order_rules.py`). Protective sources are exempt (flatten plans an extended-hours limit); `STP` orders are unchanged.

**A practice order's own expiry** (#816, ADR 052 amendment). `good_for_sec` -- seconds, `null` by default -- gives a `place`, or a `bracket`'s entry, its own expiry on Paper and Sim: the practice broker sets the row's `expires_ts` to the earlier of its TIF's (the `DAY` close; none for `GTC`) and its placement plus `good_for_sec`, by the venue's clock (the playhead on Sim), and the row carries `good_for_sec`. At that second the order expires as a `DAY` order does at the close: an `expired` ledger event stamped at its own expiry, status `Expired`, `reason_code: PRACTICE_GOOD_FOR_EXPIRED` ("Expired unfilled: its 3 s ran out"); a print after it never fills it, even when one Sim jump crosses both, and a scrub back before it restores the order working. A bracket's exits keep the entry's TIF expiry and never carry `good_for_sec`; an entry that expires unfilled takes its waiting exits along (`PRACTICE_PARENT_CANCELLED`, "its entry expired unfilled"). A cancel that reaches an order already past its own expiry -- its good-for second or its `DAY` close -- records the expiry at that second instead and answers `ok: true`, `verified_gone: true`, `closed_by: <the expiry's code>`: by the venue's clock the order was gone before the cancel came. Anything but a finite number above zero is refused `GOOD_FOR_INVALID`; on Live the field is refused `GOOD_FOR_LIVE` (IBKR's GTD would need its own ADR, and Nova's bot never trades Live). `replace` and `cancel` ignore it -- a replace keeps the order's expiry. The execution record's payload keeps it beside `tif`. Nova's bot sends it on a Sim replay's entry only, as the sleeve's `working_ttl_sec`, so a jump of the playhead never fills its entry past that TTL; on Paper and at the live edge the bot's own TTL cancel is unchanged.

**The ticket's Flatten** (QA R32 / R42, 2026-09-22): `POST /api/ibkr/order` may carry `intent: "flatten"` -- the rail's Flatten, the quick-bar Flatten and the `exit_pos` / `cancel_and_exit` Nova Actions send it. The route sends it as source `flatten` with `ExecutionCommand.intent: "flatten"` (a protective source: never clamped by the test quantity gate and placeable while disarmed, like KILL), and the execution door accepts it, inside the execution lock, only when it closes shares not already being closed -- the side reduces the venue's own position, and the size does not exceed that position less the closing orders already working on the venue (open orders) or committed and not yet listed; no `short_entry` and no legs. Anything else is refused `FLATTEN_NOT_A_CLOSE` before any send ("cancel that order first, or use KILL" when a close is already working), so two flattens can never both fill into a short. The practice broker also cancels, at the fill, a SELL that would fill past what is held (`PRACTICE_NO_SHORTS`). A protective order that fills inside the send frees its in-flight commitment at once (QA R31). The mirror holds for a cover: the practice broker cancels, at the fill, a BUY that would buy past the short (`PRACTICE_OVERCOVER`, ADR 048). On Paper and Sim the desk's position is the shares yours to close -- your own plus any handed to you (ADR 072, `/api/ibkr/positions`) -- so the Flatten sizes from them, and a close past them while another trader holds the stock is refused `OWNERS_NOT_YOURS` (or `OWNERS_TRADER_ON` while that trader is On) at the door and again at the fill (`recording-and-replay.md`, "Three traders' books"); an On trader's shares are yours to close once you switch it Off.

**Manual-ticket protective legs** (operator decision on #91, 2026-09-20 -- supersedes "OCO / bracket stay off the manual ticket"): OCO stays off the manual ticket. A bracket reaches it only as the operator's optional default take-profit / stop-loss from Settings > Trade (`nova.trade.defaults.v1`), **off by default**. When on, an opening **Limit** entry (BUY while not short, or SELL with `short_entry`) posts `take_profit_price` + `stop_loss_price` with its `/api/ibkr/order` request, and the route sends `operation: "bracket"` (`entry_price` = the limit) through the same `execution.service.execute` -- never a second place path. Other entry types are refused while the defaults are on rather than sent unprotected; exits never carry legs; protective sources (`flatten`, `kill`, `cancel_working`) are refused a `bracket`. A bracket is checked like a place: whole shares, side agrees with `short_entry`, leg prices on the correct side of the entry, BuyingPower for a long entry, and no long bracket while the account is short that symbol.

Receipt includes stage timings (`validation_ms`, `persisted_ms`, `broker_sent_ms`, `broker_ack_ms`, `filled_ms`). The receipt adds `venue` (`live | paper | sim`), the desk venue the order was sent on (`mode` is the broker's label: `paper` there can also be the legacy Gateway).

**One venue per send** (#655, audit 2026-09-30; owner `execution/venue_door.py`). `execute` reads the desk's venue once, under its lock, and the order is validated against, committed on and sent to that venue -- a venue pill clicked mid-check refuses the order `VENUE_CHANGED` ("the desk moved ... it was not sent; place it again") and never sends it elsewhere. An order id is only meaningful on the venue that issued it (practice ids restart at 1 per venue; IBKR's are IBKR's), so in-flight commitments (`execution.inflight`), order watches (`execution.telemetry`: IBKR's by id, a practice venue's by `(venue, id)`) and releases are all per venue: a Paper sell still working never refuses a Live exit, and Paper's fill of order N never marks Live's order N filled. `expected_venue` on the command makes the door refuse `VENUE_CHANGED` when the desk is elsewhere; `DELETE /api/ibkr/order/{id}?venue=`, `PATCH` `venue` and `POST /api/ibkr/order` `venue` accept it, and the bot's and Who-trades cancels send their trade's venue. The desk's Cancel sends the venue its row came from: the account snapshot (`ibkr/ibkrAccountPoller.ts`) carries `venue`, a venue change clears the old venue's rows and reads the new one at once, and a read that finishes after the switch -- or another window's snapshot of another venue -- is dropped, so the desk never shows the old venue's orders or positions, not even as "last known" (#657). The Who-trades view resets on a venue change too.

**KILL stays on one venue, and stops if the desk leaves it** (#1281; the operator's decision, 2026-11-04: "Stop and say so"). The header's Emergency KILL reads the venue once, at the click (`getConfirmedDeskVenueSnapshot`, the venue the desk shows), and names it on both its legs: `DELETE /api/ibkr/orders?all_symbols=true&venue=` and `POST /api/ibkr/flatten-account?venue=`. The two other cancels of a whole book read it before their confirm and name it too: the Cancel All hotkey, and the header's Working menu (`DELETE /api/ibkr/orders?symbol=&venue=`, which shows what the cancels answered). A caller that names none gets the desk's venue on arrival, read once; either route answers 400 to a `venue` that is not live, paper or sim. Every cancel and close then carries `expected_venue`, and `flatten_account_with_retry` holds that venue across its passes: a second pass works the same venue and never reads the desk's again. At the first sign the desk left it -- it was elsewhere on arrival, a list was read after the move, or the door refused `VENUE_CHANGED` -- nothing more is sent and there is no second pass, so no close and no cancel by number reaches the venue the desk moved to. KILL does not finish on the venue it read: `target_venue` keeps its limits, so this adds no way to Live, and the protective exemptions are unchanged (KILL still runs disarmed). A flatten that stops answers `{ok: false, reason_code: "VENUE_CHANGED", venue, moved_to, results, cancels, left_open, working_orders, error, attempt}`. `left_open` (`["ABCD 100", "WXYZ -50"]`, signed) and `working_orders` (a count) come from that venue's own book whatever the desk shows (`kill_switch.sweep.held_positions` / `read_working`), each `null` when it cannot be read, never "flat". `error` says all of it for KILL's failure dialog, including that KILL cancels first, so a position left open may have no stop; what is left is the operator's to close on that venue. `DELETE /api/ibkr/orders`, with `symbol` or `all_symbols`, stops the same way: `ok: false`, `failed` lists the refused cancel, and `error` says the cancels stopped.

**A desk order names the venue the operator acted on** (#1283; the policy is #1281's: stop and say so). `POST /api/ibkr/order` takes `venue` (`live | paper | sim`, optional), sent as `expected_venue`; the route answers 400 to one that does not exist. The desk reads it at the gesture, before any confirm (`getConfirmedDeskVenueSnapshot`): a hotkey once at the keypress, for every send that keypress makes, `cancel_and_exit`'s cancels included; the rail's and the position's Flatten at the click; Fill now at the click, for its cancel and its place; the ticket at Place. A desk that has left it refuses the send `VENUE_CHANGED` ("The desk moved from Paper to Live: nothing was sent."), a flatten included: `intent: "flatten"` passes the arm latch, not this check, and it was the one send a move's disarm did not stop. Nothing finishes on the venue that was left and nothing is resent, so what is open there is the operator's to close. Before any status has answered the desk has no venue to name, and the door reads its own as it always did; so does a caller that names none.
Paper and live share this path; only Gateway credentials/port and safety gates differ. `auto_live` remains rejected -- a spend command whose `source` is not one of the listed values (e.g. `auto_live`) is refused `SOURCE_INVALID`; so are `approve` and `auto_paper`, the retired Phase D executor's sources (ADR 025), while ledger rows that already carry them still read. Short opening requires `short_entry: true` and the short check ("Short selling" above, ADR 048), `IBKR_SHORT_ENABLED` on Live (ADR 009).

**Kill switch** (D-037, ADR 025; owner `backend/kill_switch/`): a persisted latch (`kill_switch_state.json` under the operator cache, `schema_version: 1`; unreadable or unknown version reads tripped) that `execution.service.execute` checks before every `place` / `bracket` from a non-protective source, manual and bot included -- refused `KILL_SWITCH`; `kill`, `flatten`, `cancel_working` and every cancel still reach the broker. `GET /api/kill-switch` -> `{tripped, reason, ts}`; `POST /api/kill-switch` trips it (latch first, then the working orders of every venue that has any are cancelled through the `kill` source -- Live while IBKR is connected, else a stated error "Gateway disconnected: Live orders were not swept"; Paper always, even with the Gateway down (#656); Sim while its scratch account is open -- each cancel through the execution door with `ExecutionCommand.target_venue`, which only a `kill` cancel may carry (anything else is refused `TARGET_VENUE_REFUSED`), and a failed read is a stated failure, never "nothing to cancel"; the stops that protect a held position stay resting, ADR 048, "Short selling" above) and answers the status plus `sweep: [{venue, cancelled, failed, kept, error, note}]`, `persisted`, `receipt_error` and the legacy summed `cancelled_order_ids` / `failed_cancel_order_ids` / `kept_order_ids` (the route is async, on the app's loop: #656's lock from a second loop is gone); `POST /api/kill-switch/reset` clears it and is the only thing that does. A trip writes a `kill_switch` receipt to the event log. The control is a card on the Bots page. The header's Emergency KILL (bot to L0, desk lock, cancel, flatten) is a separate composite, on one venue ("KILL stays on one venue" above). The Nova OS verdict, the `signal | confirm | auto_paper` ladder, the staged approval queue and `/api/strategy/executor/*` were removed (ADR 025).

---

## A protective stop outside regular hours (ADR 007, operator decision 2026-11-05)

Sent while the venue's clock stands outside regular hours with `outside_rth` true, the stop leg of a `bracket` or
`exit_oco`, and Nova's exit stop, is `STP LMT` on Paper, Sim and Live, its limit 2% past the stop
(`execution/stop_shape.py`). Otherwise it is a plain `STP`. `outside_rth` alone proves nothing: the ticket sets it from
the saved trading-hours preference, so it is true on a 10:00 bracket too. The clock is the send's own venue: the wall
clock on Live and Paper, the playhead on Sim, 13:00 on an early close. The shape is fixed when sent; moving the stop
moves its limit. A practice stop-limit that gaps past its limit becomes a `LMT` by a `replaced` event carrying
`order_type` (`architecture/practice-fills.md`).

## Resizing a working stop on Paper and Sim (#1023)

`replace` takes an optional `resize_qty`: the whole shares a working `STP` now covers, its price kept unless
`stop_price` moves it. Paper and Sim only; Live refuses it `REPLACE_RESIZE_LIVE`, nothing sent. The venue refuses
`PRACTICE_RESIZE_REFUSED` for anything but a stop that is live (not waiting on its entry) or a size that would take
that side's working stops past the shares held, so a resized stop can never close past flat. The `replaced` ledger
event carries `qty` only on a resize: older events read as before, with no schema bump.

## The exit-only pair and two halves (#681, ADR 007 amendment, operator ask 2026-10-12)

The operator asked Nova to follow their material's exits instead of the retired 2:1 target: sell in two halves (target 1, target 2), keep the stop where it is after the first half, and let Nova rest a target beside its exit stop on a stock you already hold. The target prices come from the setup scanners and the held read (#845, `setups.md` / `stock-read.md`); this is the order side. Owner `execution/exit_oco.py` (the rules), `practice/bracket.py` (the group on Paper and Sim), `sim/exit_oco_send.py` (the send).

**The command.** `operation: "exit_oco"` places, for shares the venue already holds, a stop for every share and one or two limits on the same side. `side: "SELL"` closes a long (stop under, targets over); `side: "BUY"` covers a short (stop over, targets under) -- a cover is a close, never refused by the daily loss limit (Invariant #7).

```json
{"operation": "exit_oco", "side": "SELL", "qty": 100, "stop_price": 9.80, "target_price": 10.30,
 "target2_price": 10.60, "target1_qty": 50, "tif": "DAY", "source": "manual", "origin": "nova_exit"}
```

Target 1 sells `target1_qty`, target 2 the rest; with no `target2_price`, `target1_qty` is absent (or every share) and target 1 sells everything. Refused before any send: `SIDE_INVALID`, `QTY_INVALID`, `QTY_FRACTIONAL_API`; `EXIT_OCO_FIELDS` (a price missing, a `target1_qty` that leaves no second half or stands without a target 2, a protective source, `short_entry`, `good_for_sec`); `EXIT_OCO_GEOMETRY` (the stop not past target 1, target 2 not beyond target 1); then, under the execution lock, the account: `NO_POSITION` (nothing held on that side), `OVERSELL` / `OVERCOVER` (more than held less the closes already in flight), `POSITION_UNAVAILABLE`. The kill switch refuses it like any non-protective order; Paper and Sim admit it by the venue's market, like a place.

**Committed once.** The door commits `qty` once, on the pair's side (`execution.inflight`), attached to the stop's order id: any other close of those shares -- a SELL, a second pair -- is refused until the stop resolves (it fills, is cancelled, or the targets spend it); a Sim rewind before the pair frees it, as any order's. The receipt's `order_id` is the stop's, beside `stop_order_id`, `target_order_id` and `target2_order_id`; the execution row keeps the second target's id in its payload (no column of its own), and the reserve payload adds `target2_price` and `target1_qty`. The ticket's Flatten counts the group once (`execution.flatten_intent`: the most any member of a group still closes).

**The first fill cancels or reduces the others.** The legs share one group: `oca_group: "oca-<stop id>"`, `leg_role` `stop` / `target` / `target2`, `parent_id: null`, ids stop then each target. The stop's fill cancels every target (`PRACTICE_OCO_CANCELLED`). A target's fill shrinks the stop by the shares it sold -- the same price, its `qty` and `remaining_qty` the shares left -- and leaves the other target working; a stop the targets spend is cancelled at once (`PRACTICE_OCO_CANCELLED`). The stop's quantity is always the shares still held, so nothing sells twice or past flat. The shrink is derived from the target's own `filled` event -- no new ledger event type, no `schema_version` change -- so a Sim rewind before the fill puts the stop back to every share, and a Paper file written before #681 reads exactly as it did (a one-target group's fill spends its stop, as one-cancels-other always did). A `replace` moves the stop's price alone and keeps the group.

**A bracket in two halves.** `operation: "bracket"` takes the same `target2_price` + `target1_qty`: one more exit (`leg_role: "target2"`; ids entry, target 1, target 2, stop), the stop for every share, shrinking as the targets fill and never moved to the entry. Refused `BRACKET_GEOMETRY` / `BRACKET_FIELDS` in the same words. With no `target2_price` every share sells at target 1, exactly as before. How a position splits (`execution.exit_oco.split`): the first half is `floor(qty x target1_fraction)` (0.5 unless the setup names another fraction strictly between 0 and 1), so an odd count gives the first half the smaller part; a position the rounding leaves one half empty of (a single share), or a target 2 not beyond target 1, sells whole at target 1.

**Live waits on its proof** (#606). The exit pair and a bracket in two halves are refused on Live, `EXIT_OCO_LIVE`, in the door's checks and again at the Live send. Live's shape, when the proof is in: IBKR orders on the reverse side, one OCA group per half with `ocaType` 3 (reduce on fill, no block) -- that half's STP and its LMT for the same shares, so a fill of either reduces the other by the shares filled (a partial target fill shrinks its stop by exactly those shares). The halves' stops sit at one price and move together (a raise replaces each); their sum is the stop the desk shows, always the shares still held. Not one group of every leg: IBKR's reduce-on-fill reduces every other member, so target 1's fill would also cancel target 2. A one-target pair is one such group; a bracket's halves are the same groups with the entry as their parent. Paper and Sim keep the halves' stops as one stop row -- the same fills at the same prices, since both Live stops trigger together.

Who sends it: Nova's exit (`stock-read.md`, "Nova takes the exit"), Nova's bot (`bot.md`, the bracket in two halves) and Approve (`stock-read.md`, "Who trades the stock": the approved plan's bracket, origin `approve`, carries the plan's `target2_price` and `target1_qty` since 2026-10-12, #845). All three split a position by the one rule above (`execution.exit_oco.split`, through `bot.first_pullback.halves.split`).

## Your own order size limit on Paper and Sim (ADR 064, operator decision 2026-10-20)

The operator chose, on 2026-10-20, an optional limit on their own hand orders on Paper and Sim: "Both, each optional", a stopless order refused while the dollar limit is set, and every box empty when it ships. It amends #444's "no cap on Paper / Sim"; Live keeps `IBKR_QTY_CAP` (the test quantity gate, `execution/qty_gate.py`, `.cursor/rules/execution-continuity.mdc`) and its PIN. Owner `backend/execution/size_limit/` (`settings` the file, `gate` the door's check and its words, `routes` the wire); UI `frontend/src/order_size_limit/` in Settings > Loss limits, under the daily loss limit.

**The setting.** `order-size-limit.json` in the operator cache, rewritten whole on every change (`write_json_atomic`):

```json
{"schema_version": 1,
 "venues": {"paper": {"max_shares": 500, "max_risk_usd": 50},
            "sim":   {"max_shares": null, "max_risk_usd": null}},
 "set_at": 1792531200.0}
```

`max_shares` is whole shares 1 to 1,000,000, `max_risk_usd` whole dollars 1 to 1,000,000, and `null` is no limit; a venue missing from `venues` reads as no limit. No file reads every limit off (`source: "default"`). A file this build cannot use -- unreadable JSON, another `schema_version`, `venues` not an object, a value out of its rule -- is **not** read as off: `source: "unreadable"` with the reason in `error`, and the door refuses every hand order that opens or adds on Paper and Sim `ORDER_SIZE_LIMIT_UNREADABLE` until a save writes a fresh file (a save over it starts from every limit off). Constants: `backend/constants_order_size_limit.py`.

**On the wire.** `GET /api/order-size-limit` -> `{schema_version: 1, settings: {venues: {paper: {max_shares, max_risk_usd}, sim: {...}}, set_at, source: "default" | "operator" | "unreadable", error}, rules: {venues: ["paper", "sim"], min_shares, max_shares, min_risk_usd, max_risk_usd}}`. `PUT /api/order-size-limit` takes `{paper?: {max_shares?, max_risk_usd?}, sim?: {...}}` (a `null` clears that one limit; fields left out keep theirs) and answers the same view; a value out of its rule, an unknown venue (`live` included) or field is `400` with `X-Nova-Reason: ORDER_SIZE_LIMIT_INVALID` and the rule in `detail` ("Max shares is 1 to 1,000,000, or empty for no limit"); a file that cannot be written is `503`, the setting unchanged. Writes need `X-Nova-Api-Key` like every mutating route. The next order the door reads meets the new numbers.

**What it reads.** `execution.service.execute`, after the daily loss limit's No new buys and under the same lock, asks `size_limit.gate.refusal` with the door's own venue. Only a `place` or `bracket` from source `manual` (the ticket, the hotkeys, the plan box's Approve) on `paper` or `sim` that opens or adds -- a BUY the door does not read as a cover (`covers_short`, the loss limit's own reading), or a SELL with `short_entry` -- meets it. Never: a SELL of what is held, a BUY that covers a short, `exit_oco`, `cancel`, `replace`, sources `flatten` / `kill` / `cancel_working` / `benchmark`, and every `bot` order (the bots, Auto-entry, the bot API: they keep their sleeve caps); never Live. Each order is read alone, when placed; a stop moved later is never refused.

**The refusals** (`receipt.reason_code`, the words in `receipt.error` -- the ticket's Last line shows them; nothing is sent):

| Code | When | Words (Paper, 500 shares, $50) |
|---|---|---|
| `ORDER_SIZE_LIMIT_SHARES` | `qty` over Max shares | "Paper allows at most 500 shares per order; this order is 800 shares. Lower the size, or change Max shares in Settings > Loss limits." |
| `ORDER_SIZE_LIMIT_RISK` | a bracket's `qty x abs(entry_price - stop_price)`, rounded to cents, over Max risk at stop | "Paper allows at most $50 at risk per order; this order risks $75 (500 shares x $0.15 from the entry 10.00 to the stop 9.85). Lower the size or bring the stop closer, or change Max risk at stop in Settings > Loss limits." |
| `ORDER_SIZE_LIMIT_NO_STOP` | Max risk at stop set and the order carries no protective stop: every `place` (its `stop_price` is a stop order's own trigger) | "Paper allows at most $50 at risk per order, and this order has no stop, so its risk is unknown. Attach a stop, or clear Max risk at stop in Settings > Loss limits." |
| `ORDER_SIZE_LIMIT_UNREADABLE` | the saved file cannot be used | "<the reason>, so Paper refuses your new orders until the order size limit is saved again in Settings > Loss limits." |

Every refusal ends "Selling what you hold, covering a short, cancels, Flatten and KILL still work." Max shares is read first. A bracket's entry is `entry_price`, else `limit_price`; a short's stop is its buy stop over the entry.

**Approve.** `POST /api/stock-mode/{symbol}/approve` reads the same limit (`gate.check` with the plan's `qty`, `entry` and `stop`) on the desk's venue before it keeps the approval: over it, `409` with `detail.reason` the code above and `detail.error` the words. A limit lowered after the approval is refused by the door at the trigger; the approval is withdrawn, `reason: "the bracket was refused: <the words>"`.

---

## Orders from the phone (ADR 070 amendment, operator decisions 2026-11-10 and 2026-11-20)

Another device may write to one prefix, `/api/phone` (owner `backend/phone/`). The request guard lets those writes
through (every other one is still `403 REMOTE_VIEW_ONLY`), and the API key middleware does not ask them for
`X-Nova-Api-Key`: the phone PIN's session opens them, and the desk's key never leaves the PC.

**The PIN** (amended 2026-11-12: one PIN). The phone unlocks with the desk's own PIN, `NOVA_LIVE_ARM_PIN_HASH` in
`.env` (`py -3 tools/set_live_arm_pin.py`). While a separate phone PIN is set (`NOVA_PHONE_PIN_HASH`, written by
`py -3 tools/set_phone_pin.py`; 6 digits, the same hash form), the phone takes that one and not the desk's.
`pin_set` is true when either exists. Every unlock reads the file, and the file wins over the API's environment,
which still holds the hash the API started with: a changed PIN replaces the old one at once. Five wrong PINs in a
row lock the phone for 300 s; the count is its own, apart from the count of wrong PINs typed on the PC. The unlock
opens the phone's door only: it never arms the desk.

**The Live padlock** (amendment 2026-11-20). Opening the padlock while the desk is on Live takes the Live PIN in the
same request (`POST /api/phone/arm {armed: true, pin}`), judged by the desk's own rule (`ibkr.safety.arm` against
`NOVA_LIVE_ARM_PIN_HASH`): the PC's PIN even while a separate phone PIN is set, and the PC's count of wrong ones
(five, then `ARM_PIN_LOCKED` for 300 s), wherever they were typed. The PIN is logged nowhere. On Paper and Sim the
padlock opens without one, as on the desk; a `pin` sent there is not read. Locking never needs one.

**The session.** One random token in memory. It ends 8 hours after the unlock, on Lock, on a newer unlock, and when
the backend restarts. Every write but the unlock carries it in `X-Nova-Phone-Session`.

**The venue on the screen** (review of PR #1346). Every write also carries `X-Nova-Phone-Venue: live|paper|sim`,
the venue the phone's screen shows when it is sent (`PhoneDoor.showing`, set before each paint). An order or a
cancel whose `venue` names another is refused `PHONE_VENUE_MISMATCH`, and one that names none takes the header's.
The desk's status poll can see a switch to Live before the phone's own heartbeat does: a button drawn on Paper
never sends to Live because another read named it. A page that sends no header is older than Live from the
phone: it trades Paper and Sim as before, and anything it would send to Live is refused `PHONE_PAGE_OUTDATED`.

| Route | Body | Answer |
|---|---|---|
| `GET /api/phone` | -- | `{schema_version: 1, pin_set, unlocked, expires_at, venue, paper, trades, armed, arm_requires_pin, now}`; `unlocked` and `expires_at` read the session header when sent; `trades` is true on every venue since 2026-11-20 (an older backend said false on Live); `arm_requires_pin` is true while opening the padlock needs the Live PIN (the desk on Live); `now` is the PC's clock (epoch s), which the phone's screens read once a second to time the link and correct their clock |
| `POST /api/phone/unlock` | `{pin}` | the status, plus `token` |
| `POST /api/phone/lock` | -- | the status |
| `POST /api/phone/arm` | `{armed: bool, pin?: str}` | the status. Locking always goes; opening on Live needs `pin`, the Live PIN (above) |
| `POST /api/phone/order` | `{symbol, side: "BUY"\|"SELL", qty, order_type: "MKT"\|"LMT"\|"STP", limit_price?, stop_price?, reference_price?, outside_rth?, intent?: "flatten", venue?: "live"\|"paper"\|"sim", idempotency_key?, client_timing, view}` | what `POST /api/ibkr/order` answers |
| `DELETE /api/phone/order/{order_id}?venue=` | -- | what `DELETE /api/ibkr/order/{order_id}` answers |
| `DELETE /api/phone/orders?symbol=&venue=` | -- | what `DELETE /api/ibkr/orders?symbol=` answers |
| `DELETE /api/phone/orders?all_symbols=true&venue=` | -- | what `DELETE /api/ibkr/orders?all_symbols=true` answers: every working order on the venue, on every stock |
| `POST /api/phone/venue` | `{venue: "live"\|"paper"\|"sim"}` | the status, plus `left` (what `POST /api/desk/venue` answers: Nova's entries cancelled on the venue left) and `gateway` (the Live Gateway's words when the switch to Live asked for it and it had something to say, else null). Amendment 2026-11-13 |
| `GET /api/phone/venue/effects` | -- | `{venue, lines: [str], unknown: [str]}`: what leaving the desk's venue now would cancel or change, in plain words; `unknown` names a check that could not be read. No session needed (a read) |
| `POST /api/phone/sim/clock` | `{paused: bool}` or `{minute_from_open: int, symbol?: str}` | what `POST /api/sim/clock` answers. Any other key is `422`; off Sim the desk's own `409` |

Refusals are `{"detail": {"reason": <code>, "error": <words>}}`:

| Status | `reason` | When |
|---|---|---|
| 401 | `PHONE_LOCKED` | no session, an ended one, or a wrong token |
| 403 | `PHONE_PIN_REQUIRED`, `PHONE_PIN_NOT_SET`, `PHONE_PIN_INVALID`, `PHONE_PIN_LOCKED` | the unlock |
| 403 | `ARM_PIN_REQUIRED`, `ARM_PIN_NOT_SET`, `ARM_PIN_INVALID`, `ARM_PIN_LOCKED` | opening the padlock on Live: the desk's own Live PIN refusals, in its words |
| 409 | `PHONE_VENUE_MISMATCH` | an order or a cancel whose `venue` is not the one `X-Nova-Phone-Venue` says the screen showed |
| 409 | `PHONE_PAGE_OUTDATED` | an order or a cancel bound for Live from a page that sends no `X-Nova-Phone-Venue` (one built before 2026-11-20): reload the page on the phone |
| 409 | `PHONE_NO_VIEW` | a new entry whose `view` has no `book` or no `instance`: the phone received no Level 2 to price it from. A sell out of a long, a buy that covers and a Flatten are not held |
| 422 | -- | an order without `client_timing` or `view`, or with a field the phone does not send |

**What an order becomes.** The phone's route builds the desk's own `OrderRequest` with the venue the operator
tapped on (`venue`, the one the phone's screen showed; none named is the header's, or for an older page the desk's
venue at receipt) -- `live`,
`paper` or `sim` (Sim since 2026-11-13, Live since 2026-11-20) -- and calls the desk's own handler, so the command
is the one a desk order makes (`source: "manual"`, or `flatten` with `intent: "flatten"`) with that
`expected_venue`. The door refuses it `VENUE_CHANGED` when the desk is no longer on that venue, so a tap on one
venue never trades another after the desk moved. A cancel's `venue` is handed on the same way: an order id means
nothing on another venue. Every gate of the door judges it: the arm latch, the stale view (ADR 045), the size
limit (ADR 064), the loss limit, and on Live the IBKR door's own keys (Invariant 7), the account pin (ADR 013) and
the Live share limit (`IBKR_QTY_CAP`, `/api/ibkr/status` `qty_cap`), which cuts a manual place to the limit and
never a Flatten. It never carries `short_entry`, bracket legs or a `target_venue`.

**The Trade screen sends the desk's own order body** (amendment 2026-11-12): the phone's ticket is the desk's ticket
code (`hotkeys/runNovaAction`, `ibkr/placeOrder`) posting to this prefix, so a body may also carry `tif`,
`short_entry`, `take_profit_price` and `stop_loss_price`. The route reads past all of them: the order is built with
the default time in force (DAY), no short entry and no legs. The `venue` the desk's code names is kept (above).
`stop_price` (a `STP` order's trigger) and `reference_price` (the bid or ask a limit was priced from) are passed on.
An `order_type` other than `MKT`, `LMT` or `STP` is `422`.

**The venue from the phone** (amendment 2026-11-13). `POST /api/phone/venue` calls the desk's own
`POST /api/desk/venue` handler, so a switch from the phone is a switch of the desk: it disarms. A switch to Live
then asks for the live Gateway (`ibkr.client.request_gateway_mode("live")`), as the desk's pill does; its words
come back as `gateway` only when its `launch_action` is not `noop`. `GET /api/phone/venue/effects` reads, before the
tap, what leaving the venue would do: the padlock when it is open (`agent_desk.safety.switch_changes`). A reader
that fails is named in `unknown`, never read as nothing. Since the bots retired (ADR 072) there is no Bot dial to
follow the venue (`stock_mode/leave.py` is gone). Leaving Paper cancels Claude's and the brain's unfilled entries
there (ADR 072 Amendment 4, `traders.md` "Paused"): the menu names each one before the tap (kind `trader_entry`),
and the switch's `left` lists each one cancelled.

**Its clock and its view.** `client_timing` and `view` are required, so the stale-view gate never skips a phone order.
The phone writes `action_wall_ms` on the PC's clock (its own clock plus the offset the link test measures from
`GET /api/market-view/gate`'s `checked_at`), and `view.book` is the last Level 2 version its socket received, with the
`instance` from that socket's `subscribed` frame. On the phone's screens the offset comes from the heartbeat
(`GET /api/phone`'s `now`) and is set once for the page (`utils/deskClock`): the desk's view registry and the
desk's order stamps read that clock, so `view` is the desk's own stamp -- the book version the phone drew, with
`desk: {silent_ms, transit_ms, undrawn_ms}` measured on the PC's clock.

---

## Execution venue provenance (#713)

Execution ledger payload JSON adds `venue: "live" | "paper" | "sim"`, stamped
from the execution door's resolved venue at reservation. The broker `mode`
label remains unchanged; `paper` can name the legacy IBKR Paper Gateway.
Ambiguous legacy rows remain unverified rather than joining a practice book.


## Live order state: orderRef, whyHeld, reconnects and IBKR's own events (audit 2026-10-09)

Failure modes other IBKR projects documented (QuantConnect Lean's IBKR brokerage issues 156, 242 and 249;
ib_async's bracket helper), closed on Nova's Live path. Every reason code below is new.

- **Nova's reference on every Live order** (owner `execution/order_ref.py`). A Live place or bracket gets
  `order_ref` = `nova-` + the first 16 hex characters of its execution id, written to the ledger's new
  `order_ref TEXT` column (indexed) with the row's `sent` stage -- before the order leaves -- and sent as IBKR's
  `orderRef`. A bracket's exits carry `<ref>-tp` / `<ref>-sl`. A replace sends the working order's own
  reference (a modify is the order whole again; a blank one would erase it). `GET /api/ibkr/orders` and the
  closed rows add `order_ref: string | null`. IBKR does not enforce orderRef uniqueness, so a reference names
  an order only with its symbol, side and sent quantity, and its permId when both sides know it; more than
  one order passing all of them is `ORDER_REF_AMBIGUOUS` -- the row's `error` names the order ids and Nova
  picks none.
- **A send Nova could not see finish** (`SEND_UNKNOWN`, #725). The row now stays `sent` (it read `failed`),
  with the error, the reason and its reference. When the send itself ends, the row takes the order id it got
  (`reason_code: SEND_FINISHED_LATE`, error cleared); otherwise the sweep finds the order by its reference
  (`SEND_RESOLVED_BY_REF`), in the working or closed orders or in executions carrying it (the same symbol
  and side, the row's permId when known, and no more shares than the row sent), or -- once
  completed orders have answered with none -- closes the row `abandoned` `SWEEP_NEVER_SENT`. The receipt is
  unchanged.
- **Order ids are never reused** (Lean issue 242). Before a session becomes READY, ib_async's next id is raised
  above the highest Live order id any ledger row names (entry or bracket leg; Paper and Sim rows excluded) and
  the highest id among this client's executions the session read back (`execution/order_id_floor.py`). When
  that floor cannot be read, the session is not made READY (`order_id_floor_unreadable`; the watchdog's
  stuck-unusable reset asks again). The sweep never takes an IBKR order whose reference differs from the row's as that row's outcome: the row stays
  `unverified`.
- **whyHeld.** IBKR's `orderStatus.whyHeld` (`locate`: shares to short not found yet; a trigger or a parent)
  is kept on the order's watch, on order rows as `why_held: string | null`, and in the ledger's new
  `why_held TEXT` column as the last hold IBKR named (kept after it clears). A `locate` hold logs a warning.
- **Each READY is reconciled** (owner `execution/reconnect_reconcile.py`; state in `ibkr/session_fills.py`).
  A reconnect builds a new `IB()`, and ib_async reads the gap's fills back without `execDetailsEvent`. On every
  READY the fills no handler heard go to their order's watch as if heard live (its row, its in-flight shares,
  its fill evidence), or are claimed below; IBKR's positions are compared with the last ones it reported, with
  the executions known then; and after the first READY the startup sweep runs again over this process's own
  Live rows too, closing them only on the broker's evidence (never `abandoned`). The first READY's positions
  are the baseline. Each position update between READYs claims fills no handler heard, and one the fills
  do not explain after `IBKR_POSITION_GAP_GRACE_SEC` (3; IBKR can send the position before its fill) is a
  position gap.
- **Commissions.** A fill's commission counts once IBKR's report for that execution has arrived
  (`CommissionReport.execId` equals the execution's); before then a row's `commission` is null, never the
  0.0 ib_async pre-fills. A read-back fill whose report can never reach Nova (no order for it in the session)
  makes the ledger `commission` NULL: unknown.
  **A position's session commission is whole or unknown, never part (#810).** A position row's
  `commission: number | null` (owners `execution/store_facts.session_commission_by_symbol`,
  `ibkr/position_commission.py`) is the sum of the symbol's reports this session only when every one of its
  filled place / bracket rows that reached a closed broker state has a report -- a cancelled order's partial
  fill included; a row with no fill never counts. One such fill with a NULL commission makes it `null`. `null`
  therefore means no fill this session, a report still missing, or an unreadable ledger; a reported `0` stays
  `0`; the desk draws `null` as a dash. A report that arrives late completes the sum on the next read, and one
  turned back to unknown makes it `null` again (the kept read follows the ledger generation, #554). The day P&L
  meter reads the same answer (`architecture/schema/bot.md`).
- **Closure notices.** Error 10148 (a cancel of an order already closed) and Error 201 naming the OCA group
  never latch as an order's hard error. A Live place closed with one reads `cancelled`, receipt `ok: true`.
  A cancel answered 10148 `state: Filled` is receipt `ok: true`, `reason_code: CANCEL_TOO_LATE`,
  `broker_status: "Filled"`, and the order's place row is never marked Cancelled.
- **A bracket whole, or taken back** (owners `ibkr/order_bracket.py`, `execution/bracket_guard.py`). A leg's
  `placeOrder` that raises -- the entry's included -- cancels itself and the legs before it (it may have
  reached the Gateway before it raised); the adapter's result adds `taken_back:
  number[]` and `not_taken_back: number[]`. A leg IBKR closes before any working status, within
  `IBKR_BRACKET_LEG_REFUSAL_WINDOW_SEC` (5) of the send, cancels the legs still open on Live: row `failed`,
  receipt `ok: false`, `reason_code: BRACKET_LEG_REFUSED`, the error in IBKR's words. If the entry has filled,
  nothing is cancelled and the error says the position has no stop.
- **IBKR events no Nova order claims** (owner `ibkr/unclaimed.py`, memory only, the last
  `IBKR_UNCLAIMED_KEEP` (50)). Kinds: `liquidation` (an execution with `liquidation` set or a negative order
  id: IBKR's own order, Lean issue 156), `position_gap` (a position that moved by more than the fills read
  back, or a position update, explain), `outside_fill` (another client id), `order_error` (an IBKR error on an order the session
  knows and no watch holds; it was dropped without a word). A liquidation and a position gap log an error and
  write one Nova OS event receipt each, `payload: {event: "ibkr_liquidation", symbol, side, shares, price,
  exec_id, order_id, perm_id, client_id, account, order_ref, time}` and `{event: "ibkr_position_gap",
  account, symbol, before, after, by_fills, unexplained}`. `/api/diagnostics` adds the `ibkr_unclaimed` row
  (group `gateway`): `fail` on a liquidation or a position gap this run, `warn` on outside fills or order
  errors, `ok` otherwise; `evidence: {counts: {kind: n}, events: [{kind, ts, ...}] newest first, checked_at}`.
