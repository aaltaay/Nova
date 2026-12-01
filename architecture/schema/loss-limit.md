# Data schema: The daily loss limit

## One daily loss limit (ADR 056, operator decisions 2026-10-15)

One dollar line for every account -- Live, Paper and Sim -- that counts every trade opened today,
whoever opened it: since ADR 072 the **Account** line, beside a line each for your trades, Claude's and the
brain's ("Four lines" below). It replaces the bot trip and the all-stop (ADR 032, superseded). Owner: `backend/loss_limit/`.

**The desk day** (`loss_limit/state.desk_day`, operator decision 2026-10-27, #1090). The loss limit's day is the
trading session the rest of the desk uses (`market.session_key_et`, read through `practice.clock.session_day_start_ts`):
it begins at 04:00 ET of an exchange day, and a weekend or NYSE holiday belongs to the last exchange day before it.
So a Friday's count and its warnings and trips hold through Saturday and Sunday and end at the next exchange day's
04:00 ET -- Monday, or Tuesday after a Monday holiday (`market.next_exchange_day`). Weekdays are unchanged: 03:59 ET
is still the day before, 04:00 ET the new day. Until 2026-10-27 it was the plain calendar clock
(`practice.clock.day_start_ts`), which turned at 04:00 on a Saturday and a Sunday too and so cleared a Friday lock.

**What it counts** (`loss_limit/count.py`, pure). Per account, the trades opened today (since the desk day began):
for each stock with fills today, the cash those fills moved (a buy pays, a sell
receives), less their commissions and fees, plus the shares still held at the account's own mark. A
stock the account already held when the day began -- its shares now less today's net fills is not
zero -- never counts and is never sold, however it was traded today. An open position with no usable
mark makes the figure unknown (`pnl: null`, `unknown` says why); an execution whose commission IBKR
has not reported counts without it (`costs_unknown`, a count of such fills).

- **Paper**, and **Sim while the desk is on Sim at the live edge**: the practice ledger's orders filled
  since its day began (`fill_ts`, `filled_qty`, `avg_fill_price`, `fees`, and whose order it was:
  `order_source`, `bot_id`, `order_origin`) and its positions at the ledger's mark. Sim off the live
  edge, or with the desk elsewhere, is not counted (`unknown` says so).
- **Live**: IBKR's own -- `ib.fills()` (today's executions, read back at every connect) for the account
  Nova is logged into, and `ib.portfolio(account)` at IBKR's `marketPrice`; stocks only (`secType`
  `STK`). IBKR not READY is an unknown. Every Live fill is yours: neither AI trader trades Live.

**When it acts** (`loss_limit/watch.py`, every `LOSS_LIMIT_POLL_SEC`, 1 s). Two marks per line that is
set, per account: 80% of the line's limit (`LOSS_LIMIT_WARN_FRACTION`) and the limit. A mark is crossed
only after that line's loss stays at or past it for `LOSS_LIMIT_CONFIRM_SEC` (10 s) in a row; a reading
under it, or an unknown one, starts the wait again. Each mark acts once per account, line and day:

- 80%, with Warn me: `warned_at` / `warned_loss` -- the desk's notice and voice line.
- the limit: `tripped_at` / `tripped_loss` / `limit_usd` -- the desk says it whichever boxes are
  checked (no silent blocks); No new buys reads it; with Auto sell, what the line counts open from today
  is closed (`loss_limit/sell.py`): its working orders cancelled (source `cancel_working`),
  then a protective close through the execution door -- source `flatten`, origin `loss_limit` (the
  Account line) or `loss_limit_you` / `loss_limit_claude` / `loss_limit_brain` (a trader's own line),
  `target_venue` the account, and `intent: "flatten"` on Live and on the practice account the desk shows (the
  door then holds it to the position less the closes working; a practice account the desk does not show is
  closed for the shares its own ledger holds, as the Live Trader bot's closes are) -- at market on Paper and Sim, and on Live at market
  in regular hours and a marketable limit outside them (`execution.flatten_exit`), up to
  `LOSS_LIMIT_SELL_RETRIES` (3) tries each. `sold: [{symbol, side, qty, ok, order_id, error}]` and
  `sell_error` (the first failure, or null) are written beside the trip. The trip is saved with `sell:
  "pending"` before any order goes out and `"done"` once the closes answered: a sale a restart interrupted
  is taken up again by the next pass that can count the account (it closes only what is still held from
  today), and the desk holds the trip's notice while it reads `pending`. Each close is added to `sold` the
  moment it answers, so a close sent before a restart is kept. One sale per account per pass: a second line
  that trips in the same pass is saved `pending` and sells on the next pass, from a fresh count.

**No new buys** (`loss_limit/gate.py`). While it is checked and a line that holds the order's sender
tripped today, the execution door refuses on that account every order that opens or adds -- a BUY that
covers nothing, a SELL that opens a short -- from any non-protective source: `LOSS_LIMIT_NO_NEW_BUYS`
with the line's words, the Account line's "Daily loss limit reached on Paper at 09:32 ET (down $451.03
against your $405 limit): no new buys until 04:00 ET Fri Oct 16. Selling what you hold, covering a
short, cancels, Flatten and KILL still work. To buy again, raise the limit or uncheck No new buys in
Settings > Loss limits." The checkbox is yours: it decides whether the Account line and the You line stop new
buys. A trader's own line stops that trader whatever the checkbox says ("Four lines" below). The desk's sensors read
`stopped(account, actor="you")` (`sensors/adapters/desk.py`); the watching strategies read the Account line
(`bot/door.py`, `line_stop`). A position's own exits -- stops,
targets, Nova's exit -- are never held or replaced.

**The setting** -- `loss-limit.json` in the operator cache (owner `loss_limit/settings.py`):

```json
{"schema_version": 3, "limit_usd": 2000, "you_usd": null, "claude_usd": 500, "brain_usd": 500, "warn": true,
 "no_new_buys": true, "auto_sell": false, "set_at": 1792071300.0}
```

`limit_usd` is the Account line; `you_usd`, `claude_usd` and `brain_usd` your trades', Claude's and the brain's
lines, null for no line. Each is whole dollars, `LOSS_LIMIT_MIN_USD` (10) to `LOSS_LIMIT_MAX_USD` (1,000,000).
No file reads the defaults ($2,000 on the Account line, no You line, $500 (`LOSS_LIMIT_TRADER_DEFAULT_USD`) on
Claude's and on the brain's; Warn me and No new buys on; Auto sell off). Older files read without losing what
you set, and the next save writes version 3:

- `schema_version` 1 -- `{limit_usd, warn, no_new_buys, auto_sell, set_at}`, ADR 056's one line -- reads as the
  Account line with those values unchanged, no You line, and Claude's and the brain's lines at $500.
- `schema_version` 2 -- `{limit_usd, you_usd, bots_usd, warn, no_new_buys, auto_sell, set_at}`, ADR 063's three
  lines -- reads with `limit_usd`, `you_usd` and the three checkboxes unchanged and Claude's and the brain's lines
  at $500. Its `bots_usd` is dropped; when it held dollars the answer's `settings.notes` says "The Bots line is
  retired (ADR 072): its limit was dropped. Claude and the brain each have their own line now." until the next save.
- A version 3 file with `claude_usd` or `brain_usd` missing reads that line at $500; an explicit null is no line.

An unreadable file, an unknown `schema_version` or a value out of its rule reads the defaults with `error`
saying so; the next save writes a fresh file. One save at a time (a lock across read, change, write and
publish), so two saves sent together each keep their change.

**Today's record** -- `loss-limit-state.json` in the operator cache (owner `loss_limit/state.py`):
`{schema_version: 3, day: "YYYY-MM-DD", accounts: {ACCOUNT: {LINE: {warned_at, warned_loss, tripped_at,
tripped_loss, limit_usd, sell, sold, sell_error}}}}` (`sell`: `pending` | `done`, written only with Auto
sell), `ACCOUNT` one of `live` / `paper` / `sim`, `LINE` one of `account` / `you` / `claude` / `brain`. A version 1
file kept one record per account (`accounts: {ACCOUNT: {warned_at, ...}}`); it reads as each account's
`account` line, so a trip from before the upgrade still holds. A version 2 file's `account` and `you` lines are
kept and its `bots` line is dropped. A file from an earlier desk day reads
empty; on a Saturday or Sunday Friday's file is still today's. A file Nova cannot read reads empty with `error` set: the watcher counts again within a second
and trips again if the loss is still past the line. Any change to the setting clears today's records
on every account and line.

**On the wire.**

- `GET /api/loss-limit` -> `{schema_version: 3, settings: {limit_usd, you_usd, claude_usd, brain_usd, warn,
  no_new_buys, auto_sell, set_at, source: "operator" | "default", error, notes?: [string]}, day (the desk day's session key),
  until (epoch of the next exchange day's 04:00 ET), accounts: {ACCOUNT: {name, counted_at, pnl, loss, unknown, stocks: [{symbol, pnl, shares,
  by: {you: {pnl, shares}, claude: {pnl, shares}, brain: {pnl, shares}, earlier_bots: {pnl, shares}}}],
  held_before: [symbol], costs_unknown, lines: {LINE:
  {on, pnl, loss, warned_at, warned_loss, tripped_at, tripped_loss, limit_usd, sell, sold, sell_error,
  no_new_buys: STOP | null}}, no_new_buys: {you: STOP | null, claude: STOP | null, brain: STOP | null}}}, error, rules:
  {min_usd, max_usd, warn_fraction, confirm_sec}}`. `STOP` is `{account, line, tripped_at, loss,
  limit_usd, until, text}`; `lines[LINE].no_new_buys` is the stop that line holds, `no_new_buys[WHO]`
  the one that holds that trader now (the Account line's first). `on` is false for a line with no
  dollars; its `pnl` and `loss` are still counted. `settings.notes` is present only when reading an older file
  dropped something. Version 2 keyed `by` and `no_new_buys` by `you` and `bots`; version 1 had the Account
  line's record fields and one `no_new_buys` at the top of each account.
- `PUT /api/loss-limit {limit_usd?, you_usd?, claude_usd?, brain_usd?, warn?, no_new_buys?, auto_sell?}` saves
  (`you_usd` / `claude_usd` / `brain_usd` null turns that line off), clears today's records, restarts every 10-second
  wait, and answers the `GET` shape. `400` (`detail` the rule in words, header
  `X-Nova-Reason: LOSS_LIMIT_INVALID`) for a value out of its rule or an unknown key -- `bots_usd` among them, with
  "The Bots line is retired (ADR 072)" in its words; `503` when the file cannot be written (unchanged). Only you
  set a line: a request carrying `X-Agent-Seat` (Claude's session) or `X-Nova-Brain-Session` (the brain's program)
  is refused `409` with `X-Nova-Reason: TRADER_OPERATOR_ONLY` -- a trader never raises its own day stop.

**On the desk.** Settings > Loss limits (a left-menu entry under Sensors): Daily loss limit ($, "the whole
account"), then one column per trader -- You, Claude, The brain -- whose first row is that trader's daily loss
limit ($, empty: off) and whose other rows are its limits (`traders.md`, "On the desk"), then Warn me, No new buys
and Auto sell ("sell what's held") for every line, each with a hover tip in the words above. A `settings.notes`
line is shown under the checkboxes. The desk's notices read
`GET /api/loss-limit` and raise one notice per account, line and day for a warning and for a trip
younger than 10 minutes -- with the voice -- naming the line ("The brain's daily loss limit reached on Paper."),
the account, the loss against the limit, and what followed (no new buys, or that trader done for today, until the
next exchange day's 04:00 ET; each stock sold
with its order id, or why not). The voice and the Orders table name a close by its origin: `loss_limit`
"Loss limit", `loss_limit_you` "Loss limit · You" (voice "Your loss limit."), `loss_limit_claude` "Loss
limit · Claude" (voice "Claude's loss limit."), `loss_limit_brain` "Loss limit · The brain" (voice "The brain's
loss limit."); an old `loss_limit_bots` row keeps "Loss limit · Bots", and rows from before ADR 056 keep their
`bot_trip` / `all_stop` labels.

## Three lines (ADR 063, 2026-10-20) -- replaced

ADR 063 added a line for your trades and one for "the bots'" beside the Account line. ADR 072 retired the bots and
the Bots line with them; "Four lines" below is the rule now. What is left of it: a version 2 setting or record still
reads (above), and an old order row stamped `loss_limit_bots` keeps its label and counts in Earlier bots' book.

## Four lines: account, you, Claude, the brain (ADR 072, operator decisions 2026-11-13)

The lines are `account`, `you`, `claude` and `brain`.

**Whose trade** (`loss_limit/accounts.py`, `loss_limit/count.py`). A trade belongs to whoever's order opened its
shares, read from the practice ledger row's own stamps by the books' one rule (`owners.whose.holder_of`,
`traders.md` "Whose an order is"): you, Claude (`origin: "claude"`), the brain (`origin: "brain"`), or a retired
bot. Nova's own closes -- KILL, the day cover, a margin call, the Account line's Auto sell -- belong to no one
(`by` null). Every Live fill is yours.

A stock's fills are read in the order they filled, and each splits across the stock's holders by the books' own
rule (`owners.split.split_fill`): it first closes shares held the other way -- its sender's own first; Nova's own
close takes from each holder in proportion to what it holds, in whole shares -- and the cash it moves and its share
of the commission go to the holder whose shares it closed. What is left opens for its sender (Nova's own close
never opens). Each book's P&L -- yours, Claude's, the brain's and Earlier bots' (`LOSS_LIMIT_BOOKS`, `stocks[].by`
on the wire) -- is its holders' cash plus their shares at the mark, and the books add up to the account's: in
cents, the last book that traded takes the rounding left over, on each stock and in total. You, Claude and the
brain each have a line; **Earlier bots' figure counts on the Account line only.**

**Which line holds whom** (`gate.actor_of` -> `you` | `claude` | `brain`, from the order's origin). The Account
line's trip holds every new entry on the account -- yours, Claude's and the brain's (ADR 068's exception for
`origin: "claude"` is gone). The You line holds only yours; Claude's line only `origin: "claude"`; the brain's
only `origin: "brain"`. Your lines (Account and You) stop new buys only while No new buys is checked.

**A trader's line is its day stop** (`traders/day_stop.py`). The separate -$500 in code for Claude and for the
brain is gone; the trader's line is the one number, on Paper (`LOSS_LIMIT_TRADER_ACCOUNT`), the one account they
open trades on. A trader is **Done for today** (`traders.md`: `done_for_today`, On refused `TRADER_DAY_STOP`; its
open trade keeps its exits, and its closes and cancels still work) when either holds:

- its line tripped today -- the loss stayed at or past the line for the 10 seconds above. The trip holds until the
  next exchange day's 04:00 ET, or until you raise the line or empty its box. **No new buys does not decide this:**
  unchecking it never lifts a trader's day stop (`gate.line_stop`).
- its own book's day is at or past the line right now. The trader's door asks this on every entry, so a new trade
  is refused in the same second the line is reached, never waiting out the 10 seconds; the notice, the voice and
  Auto sell still follow the confirmed trip.

A trader with no line (an empty box) has no day stop of its own; the Account line still holds it. The words: the
door's "Claude's daily loss limit reached on Paper at 10:12 ET (Claude's trades down $510 against its $500
limit): Claude is done for today until 04:00 ET Fri Oct 16; your own buys still work. Its open trade keeps its
exits, and its closes and cancels still work. To let Claude trade again today, raise Claude's limit in Settings >
Loss limits."

**Auto sell per line** (`loss_limit/sell.py`). The Account line closes every share opened today after cancelling
every working order on those stocks. A trader's own line -- yours, Claude's, the brain's -- closes only that book's
shares opened today (`Count.opened_today(line)`) and cancels only that book's working orders there (on Live, every
order is yours); its origin stamps the close with the line, so the count gives the sold shares back to that book.
A trader's line sells its shares whoever is managing them: a position Claude or the brain handed to you is still on
its record and its line, so its line's Auto sell closes it (`owners.rules.refusal(..., own_line=True)`), while the
trader's own order on a handed stock is still refused `OWNERS_TRADERS_STOCK`. Claude's and the brain's lines never
sell on Live: neither trades there, and the venue door refuses `loss_limit_claude` / `loss_limit_brain` on Live
(`execution.venue_door`).

**Constants** (`backend/constants_loss_limit.py`): `LOSS_LIMIT_LINES` (`account`, `you`, `claude`, `brain`),
`LOSS_LIMIT_SIDES` (the three traders' lines), `LOSS_LIMIT_TRADER_LINES` (`claude`, `brain`), `LOSS_LIMIT_BOOKS`,
`LOSS_LIMIT_LINE_KEYS` (each line's setting key), `LOSS_LIMIT_SIDE_ORIGINS`, `LOSS_LIMIT_TRADER_DEFAULT_USD`;
`EXECUTION_ORIGINS` holds `loss_limit_you`, `loss_limit_claude` and `loss_limit_brain` (and the retired
`loss_limit_bots`, so an old row still reads).
