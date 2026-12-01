# Data schema: The three traders

Part of `AGENTS.md` §3 (Data Schema). Owners: `backend/owners/` (books and rules) and `backend/traders/` (the On / Off
switches and the limits). Same law as the constitution: a wire or persisted shape changes here first, in the same
commit as the code (Invariants #1 and #5).

## Three traders: you, Claude, the brain (ADR 072, operator decisions 2026-11-13)

**Built batch by batch** (ADR 072 "Build order"). Batch 3 ("Books, rules and the switches") is built: the owners, a
trader's stock, the rules at the door, the handover, each AI trader's budget, the switches, `GET /api/traders` and
`PUT /api/traders/{trader}/switch` (`recording-and-replay.md` "Three traders' books" is the wire it changed). The brain's door, its lane and its header pill are built too (`bot.md` "The brain's door", ADR 072 build
order 5, on Paper). Batch 4 ("Limits and loss lines in Settings") is built: `PUT /api/traders/{trader}/limits`,
Settings' column per trader, each AI trader's own loss line as its day stop (`loss-limit.md` "Four lines"), and
Claude's seat reading its limits from `trader-limits.json` instead of code.

**The owners.** `owner` is one of `you`, `claude`, `brain` or `earlier_bots`, on Paper and Sim; on Live every row is
`you`. `bot` is set only on `earlier_bots` rows and names the retired holder: `bot` (the strategy bot), `auto_entry`,
`bot_api`, `live_trader`. Constants: `constants_owners.OWNERS` (`you`, `claude`, `brain`), `OWNER_EARLIER_BOTS`,
`EARLIER_BOT_HOLDERS`, `OWNER_NAMES` ("You", "Claude", "The brain", "Earlier bots").

**Whose an order is** (`owners.whose.by_of`, pure, from the practice ledger row's own stamps -- never its side, size
or time), in this order:

1. `order_origin` `claude` or `loss_limit_claude`: `claude`.
2. `order_origin` `brain` or `loss_limit_brain`: `brain`.
3. `order_source` `bot`, a `bot_id`, or `order_origin` one of `bot`, `auto_entry`, `bot_api`, `live_trader`,
   `close_bots`, `loss_limit_bots`: `earlier_bots` (`bot` the origin when it names a holder, else `bot`).
4. `order_origin` `ticket_flatten` or `loss_limit_you`: `you`.
5. Any other source `flatten`, `kill` or `cancel_working`: none -- one of Nova's own closes (KILL, the day cover, a
   margin call, the Account line's Auto sell, a lapsed lease, a flat-by close). It closes each holder's own shares,
   in proportion where more than one holds (`owners.split`).
6. Everything else: `you`.

Every share is booked at its holder's own average cost (`owners.holdings`), and the holders add up to the account to
the cent (the last holder takes the rounding). A practice ledger written before ADR 072 reads with the same rule, so
Claude's past fills are Claude's and every other bot's are Earlier bots'. Nothing is rewritten.

**A trader's stock.** A stock is a trader's while that trader holds shares in it or has an order with `effect:
"opens"` working there (`owners.rules.stock_of(symbol) -> owner | null`). Earlier bots' shares at the upgrade are
handed to you on the first read (below), so `earlier_bots` never owns a stock.

**The rules at the door** (`owners.rules`, asked by `execution.practice_checks` and again by the practice broker at
placement and at the fill, on Paper and Sim; a refusal at the fill cancels the order with the same words):

| Code | When | Words (example) |
|---|---|---|
| `OWNERS_TRADERS_STOCK` | An order that opens or adds (a BUY that covers nothing, a SELL that opens a short), from any trader, on a stock another trader owns | "XLAB is the brain's: nobody adds to another trader's stock." |
| `OWNERS_TRADER_ON` | Any order of yours (Buy, Sell, Cover, Flatten, the exit pair) on a stock Claude or the brain owns while its switch is On, unless the position there is handed to you | "XLAB is the brain's. Switch the brain off to close it yourself." |
| `OWNERS_BUDGET` | A trader's entry that would pass its budget (open shares at the mark plus working entries at their limit, this entry counted once at its price) | "The brain skipped SOFI: its $25,000 would be passed ($23,400 held + $2,500)." |
| `OWNERS_NOT_YOURS` | A close past its sender's own shares (for you: your own plus handed shares) | "You hold no SPCX; the 51 are Claude's, and Claude is On." |
| `OWNERS_OTHER_SIDE` | An order that would leave one holder long and another short (kept as a guard) | "Buy SPCX refused: Claude is short 51. One account can't be long and short the same stock." |

Your cancels, KILL, Freeze all orders and Nova's own closes are never refused here. Retired:
`OWNERS_BOT_STAYS_OUT`, `OWNERS_BOTS_BUDGET`, `OWNERS_NOTHING_TO_CLOSE`.

**Handed to you and closed by you.** Turning Claude's or the brain's switch Off hands every position it holds then:
`by_owner[].handed: true`. A handed position stays handed until that trader is flat in the stock, whatever the
switch does after (the operator, 2026-11-13): the trader may not open, add or close there (`OWNERS_TRADERS_STOCK`;
its own resting exits still fill). The marks are kept in `trader-handed.json` in the operator cache, rewritten whole
and atomically: `{schema_version: 1, handed: [{venue: "paper" | "sim", trader, symbol, at}]}`. An entry ends when the
trader's shares there are flat on that venue; a Sim entry also ends when the Sim account resets or a rewind goes back
before `at`. A missing or unreadable file reads empty and is logged; it is never guessed from the switches. Your Sell, Cover, Flatten and the exit pair size from your own shares plus handed shares
(`GET /api/ibkr/positions` on Paper and Sim counts them in `qty` and says so in `handed_qty` and `handed_from`). A
close that reaches handed shares first cancels that trader's resting exits in the stock (source `cancel_working`,
code `TAKEOVER`, inside the practice broker's placement: `owners.handover`), then sells your own shares and then the
handed ones. Each part of a fill that closes handed shares is booked on that trader's book
with `closed_by: "you"` (`fills[].parts[].closed_by`, and `fills[].closed_by` when any part has it). You never add to
a handed position (`OWNERS_TRADERS_STOCK`). A retired bot's shares still open at the upgrade read as handed from
`earlier_bots`.

**The switches** (`backend/traders/switches.py`). One per AI trader: `claude`, `brain`.

- File `trader-switches.json` in the operator cache, rewritten whole and atomically:
  `{schema_version: 1, day: "YYYY-MM-DD", switches: {claude: {on, at, by}, brain: {on, at, by}}}`. A file from an
  earlier desk day, a missing one, an unknown `schema_version` or an unreadable one reads every switch Off (with
  `error` saying why for the last two). The 04:00 ET rollover writes every switch Off. A restart within the day reads
  the file back, so a restart never hands a trade over by itself.
- **The brain wakes by itself** (`backend/traders/wake.py`, ADR 072 Amendment 2). On an exchange day
  (`market.is_exchange_day`), from 04:00 ET, Nova turns the brain's switch On once, `by: "schedule"`, at the first
  moment On is not refused and the day's row is untouched (`on: false, at: null`); the check and the write are one
  step (`switches.turn_on_untouched`). Any press that day sets `at` -- an Off pressed while it was already Off
  too -- so your Off holds until the next exchange day's 04:00 ET. A file Nova cannot read, or of an unknown
  version, is never woken over or rewritten by the wake: it may hold your Off, and `error` stays on the pill
  until your next press writes a fresh file. It is said on the brain's stream (`switch_on`). `NOVA_BRAIN_WAKES=0` in `.env` ends the schedule.
  Run by the brain's watcher every `BRAIN_TICK_SEC`. Claude never wakes by itself.
- **On** is refused `409` with `{reason, error}`: `TRADER_LIVE` (the desk is on Live), `TRADER_DAY_STOP` (the
  trader's day stop was reached today, decision 8), `TRADER_PAST_FLAT_BY` (at or after its flat-by time),
  `TRADER_OPERATOR_ONLY` (a request carrying `X-Agent-Seat`, or the brain's session key), `REMOTE_VIEW_ONLY` (the
  phone, ADR 070).
- **Off** is never refused (`traders.off`). It writes the file first, hands every position the trader holds on
  Paper and Sim (each marked at its venue's clock), then cancels its unfilled entries on both venues (source
  `cancel_working`, code `TAKEOVER`; an entry's waiting exits go with it), Claude's armed breaks and reflexes; its
  exit legs keep resting; Claude's guard skips the stock. The door refuses any new order stamped `claude` or `brain`
  while its switch is Off (`TRADER_OFF`, `traders.door`); cancels, Nova's protective sources and the trader's own
  loss line's Auto sell still go. Each step is an event on the trader's stream (`switch_off`, `handed`: "The brain is off: its 200
  XLAB are yours to close. Its stop at 4.19 keeps resting.").

**Paused** (`backend/traders/pause.py`, ADR 072 Amendments 3 and 4). An AI trader opens trades on `TRADER_VENUE`
(Paper). While its switch is On and the desk shows another venue (Live or Sim) it is paused: `paused` is
`{reason: "TRADER_PAUSED", venue, text}` (else null), its switch and its lane stay as they are, its open Paper trade
keeps its exits, and its close, cancel and stop raise still go (`bot.md`, `agent-trader.md`). When the desk leaves
Paper (`sim.mode.set_venue`), Nova cancels every unfilled entry of Claude's and the brain's on Paper (source
`cancel_working`, code `TRADER_PAUSED`; an entry's waiting exits go with it, the exits of shares held keep resting),
so no position of theirs opens during the pause. Each cancel is a row on the switch's `left`: `{venue: "paper",
symbol, order_id, by: "claude" | "brain", text}`. A trader whose switch is On gets one line on its stream when the
pause starts (`paused`) and when the desk is back on Paper (`resumed`). A cancel that fails is logged and said on
the stream; the venue change still happens. The phone's venue menu names the entries a switch would cancel
(`GET /api/phone/venue/effects`).

**The limits** (`backend/traders/limits.py`). File `trader-limits.json` in the operator cache, rewritten whole and
atomically: `{schema_version: 1, traders: {claude: {max_shares, risk_usd, budget_usd, flat_by}, brain: {...}},
set_at}`. `max_shares` whole shares 1 to 10,000; `risk_usd` whole dollars 1 to 10,000 (the most between entry and
stop); `budget_usd` whole dollars 100 to 1,000,000; `flat_by` `"HH:MM"` ET from 09:30 to 15:55. Defaults (no file,
a trader missing from it, or one value missing or out of its rule): 1,000, 150, 25,000, `"15:55"` -- Claude's
code values before ADR 072. An unknown version or unreadable file reads the
defaults with `error`; the next save writes a fresh file. A save (`limits.update`, one at a time under a lock)
changes one trader's values and writes the other trader's row back as it read, so a file holding only the brain's
row keeps it through a save of Claude's. Both traders read the file on every ask: the brain's door
(`bot.md`) and Claude's seat (`agent-trader.md`: `max_shares` and `risk_usd` at its order, `budget_usd` at the
books' door, `flat_by` for its entries and its day close). A trader's daily loss limit is its loss line
(`loss-limit.md`, "Four lines"), not in this file; `today.loss_limit_usd` on the wire is that line as a negative
number (-500), or null with no line.

**On the wire** (`backend/traders/routes.py`, loopback only; writes need the desk's API key):

- `GET /api/traders` -> `{schema_version: 1, generated_at, venue, traders: {claude: TRADER, brain: TRADER}, error}`.
  `TRADER` is `{name, on, at, can_turn_on, why_not_on, done_for_today, state, text, symbol, lane: {symbol, depth,
  tape}, position: {symbol, qty, avg_cost, mark, unrealized_pnl} | null, handed: [{symbol, qty, stop_price}], today:
  {pnl, loss_limit_usd, tripped_at}, limits: {max_shares, risk_usd, budget_usd, budget_used_usd, flat_by}, note:
  {text, at} | null, paused: {reason, venue, text} | null}`. `state` is one of `off`, `watching`, `buy_set`, `in_trade`, `done`; `text` is the pill's words
  ("Brain · In XLAB +$42.00", "Brain · Off · XLAB is yours to close", "Brain · Done for today -$500"). Claude's
  `state`, `symbol`, `lane` and `note` are the seat's (`agent-trader.md`); the brain's are its door's (`bot.md`): `symbol` and `lane` from lane 3 (`lane.why` its
  words for naming the stock), `note` its last note, `state` `off`, `watching`, `buy_set`, `in_trade` or `done`, and
  four fields only the brain has: `connected` (its program's heartbeat is fresh), `reading: [{symbol, text, source:
  "lane" | "level1"}]`, `events` (`bot.md`) and `wakes` (boolean: it turns itself On each trading morning; past its
  flat by `why_not_on.error` then ends "it turns On by itself the next trading morning"). On and not connected reads "Brain · On · its program is not running". `position`, `handed`, `today` and `limits.budget_used_usd` are the trader's own account's: Paper, whatever the desk
  shows. While `paused` is set, `text` says where the trader trades and why it waits ("Brain · Paper only · paused while you're on Live", or
  "Brain · In XLAB +$42.00 on Paper · paused while you're on Live" with a trade open; the operator, 2026-11-18:
  "desk on Live" alone did not say the brain is pointed at Paper), the pill is amber, and `paused.text` is its hover
  tip. Claude's seat writes the same words on `GET /api/agent/trader`. `done_for_today` is true once the trader's loss line tripped today or its day is at or past the line now (`traders/day_stop.py`), on any venue the desk shows.
- `PUT /api/traders/{trader}/switch {on: boolean}` -> the `GET` shape, or the refusal above. `404 TRADER_UNKNOWN`
  for another name.
- `PUT /api/traders/{trader}/limits {max_shares?, risk_usd?, budget_usd?, flat_by?}` -> the `GET` shape. `400
  TRADER_LIMITS_INVALID` (`{reason, error}`, the rule in words: "Max shares is between 1 and 10,000", "Flat by is
  an ET time from 09:30 to 15:55") for a value out of its rule, an unknown key, an empty body or a body that is not
  JSON -- the file is then unchanged; `503 TRADER_LIMITS_UNSAVED` when the file cannot be written; `404
  TRADER_UNKNOWN` for another name; `409 TRADER_OPERATOR_ONLY` for a request carrying `X-Agent-Seat` or
  `X-Nova-Brain-Session` (only you set a trader's limits); `REMOTE_VIEW_ONLY` from the phone. A change applies to
  the trader's next order; Claude's flat-by time is read at most 2 seconds late by its watcher.

**On the desk** (mockup `F:\Nova\design\brain-switches\v1`): the header carries Claude's pill and the brain's twin,
each with its switch; the words open the trader's panel (lane, position, today against the day stop, limits with a
link to Settings, and for the brain what it is reading now). Settings > Loss limits has one column per trader
(`frontend/src/loss_limit/TraderLimitsTable.tsx`), under the account's own daily loss limit:
daily loss limit, max shares, risk a trade, budget, flat by. Each box saves at once, on Enter or when it is left: a
daily loss limit to `PUT /api/loss-limit` (`you_usd` / `claude_usd` / `brain_usd`; empty is no line), Claude's and
the brain's other four to `PUT /api/traders/{trader}/limits`; a refusal is shown in Nova's words and the box reads
its saved value again. Your column: your daily loss limit is set there; Max shares and Risk a trade show your own
order size limit on Paper and Sim (`execution.md`, ADR 064: one number when both venues hold the same, "Paper 100 ·
Sim 200" when they differ, "no limit" when neither is set) and are set in the Order size limit box below; Budget
reads "the account" and Flat by "yours", neither a box. Every split reads All / You / Claude /
The brain / Earlier bots, the Account page's Calendar included, and the phone's too (the operator, 2026-11-13: "update
the calendar with you, Brain, and Claude. Including the phone version"): the phone's Account screen has its own
All / You / Bots list (`phone/screens/AccountScreen.tsx`), so batch 3 changes it with the desk's switch -- its pills,
the Calendar and its day card, the "today" rows (one per trader) and the who-chip on each position and order.

**Live.** On Live every fill is yours, no switch turns On, and `execution.venue_door` refuses any `claude` or `brain`
send to Live in words. Nothing here changes arming, `auto_live` (NO-GO) or Invariant #7.
