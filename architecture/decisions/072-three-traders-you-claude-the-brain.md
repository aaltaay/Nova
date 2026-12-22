# ADR 072 -- Three traders: you, Claude, the brain

**Status:** Accepted (the design; the build follows in the batches below -- batches 2, 3 and 5 built; amendment 1) · **Date:** 2026-11-13
**Replaces:** [[069-your-book-and-the-bots-book]] decisions 1-5 and 9's bots' rows (two books become three; the bots'
budget and Close on a bots' row go) · [[055-the-live-trader-bot]] (retired) · [[044-one-bots-page]] decisions 1-2 and 5-6
and its 2026-10-15 amendments (the Bot switch, the family keys, a strategy's On, the squares, the Bots page) ·
[[042-one-owner-for-novas-buys]] (Auto-entry and the strategy bot's buys) · [[052-the-bot-trades-a-sim-replay]] (no
strategy trades a replay; the brain may) · [[030-first-pullback-bot-on-paper]] (the first pullback trades nowhere) ·
[[037-who-trades-the-stock]] (the Who trades switch: Auto-entry, Approve and Nova takes the exit)
**Amends:** [[056-one-daily-loss-limit]] and [[063-a-loss-line-for-you-and-one-for-the-bots]] (the lines are account,
you, Claude and the brain) · [[068-claude-trades-paper-from-its-own-seat]] (an On / Off switch; its limits move into
Settings; the Account line stops Claude too; Stop Claude and Take Claude's line go) · [[071-three-lanes-for-level-2]]
(lane 3 is the brain's; decision 6 and amendment 1 go) · [[022-setup-scanner-tape-gate]] and
[[034-tape-flow-score-and-flush-exit]] (the strategies read Level 1; the tape gate and the tape's flush exit go) ·
[[016-bot-localhost-api]] (the bot API becomes the brain's door)
**Builds on:** [[007-centralized-trading-execution]] · [[018-desk-venue-vs-spend-arming]] ·
[[045-orders-refuse-a-stale-view]] · [[048-short-selling]]
**Decided by:** the operator, 2026-11-13, after the three lanes merged (PR #1312): "There are no more bots. There's
the brain, there's Claude, and then there's me." They answered the plan's questions one at a time that day (plan page
"The brain drives lane three", 2026-11-13) and approved the screens mockup v1 as drawn
(`F:\Nova\design\brain-switches\v1`). Asked four more questions while this ADR was written (multiple choice,
recommendation marked), they chose: four build PRs, each carrying the screens its own wire needs; a handed trade stays
theirs to close until flat; the Who trades switch's Sell = Nova retires with Buy = Bot (not the recommendation, which
was to keep it); and the TraderTV hosts' page stays on the rail without the bot.

## Context

- **Five holders share the bots' book on Paper** (ADR 069): the strategy bot, Auto-entry, the bot API, the Live
  Trader and Claude's seat. No strategy has shown it makes money on its own (Roadmap Phase L, Bot-Trading-Plan). The
  idea now is one model that sees every input at once: the brain.
- **Claude's seat already trades Paper on its own lane** (ADR 068, ADR 071 lane 2), with its own -$500 day stop in
  code (`agent_trader/constants_agent_trader.py`) and Stop Claude, which sells its shares.
- **Lane 3 is the bots'** (ADR 071): it follows the strategy bot's setups, a trade first.
- **Sim keeps one pile** (`practice/broker.py`: `use_owners(venue == PAPER)`), so on Sim nobody's shares are kept apart.
- **The first pullback waits on the tape** (ADR 022 / 030: GO, WAIT, VETO or BLIND), and the flush exit reads the
  tape (ADR 034). Off a lane neither can read anything, so a strategy that needs them sees one stock at a time.

## Decision

1. **Three traders.** Nova has three: **you**, **Claude** (ADR 068's seat) and **the brain**. Only they send an order
   that opens a position. Nova's own protective closes stay as they are: KILL, Freeze all orders, the day cover, a
   margin call, a loss line's Auto sell, Claude's lapsed lease and a trader's flat-by time. The strategy bot,
   Auto-entry and the Live Trader are retired, and the bot API's door becomes the brain's (decision 10).
   - **The Who trades switch goes** (ADR 037): Buy = Bot (Auto-entry) and Sell = Nova (Approve before you hold, and
     Nova takes the exit on your shares). Nova never places or manages an order of yours. An exit Nova had resting
     for you at the upgrade stays resting as your own order; Nova stops moving it.

2. **Three books in one account, on Paper and on Sim.** Each account (Paper, and now Sim's scratch account) keeps one
   cash and one buying power and, inside it, three books: yours, Claude's and the brain's. Every share, fill and
   dollar belongs to exactly one, each at its own cost, and they add up to the account to the cent. The wire says
   `owner`: `you` | `claude` | `brain`.
   - **Whose an order is** comes from its own stamps, never its side, size or time: origin `claude` is Claude's,
     origin `brain` the brain's; Nova's own closes belong to nobody and close each holder's own shares; everything
     else is yours.
   - **Earlier bots.** An order stamped by a retired bot (source `bot` with no `claude` or `brain` origin, a
     `bot_id`, or origin `bot`, `auto_entry`, `bot_api`, `live_trader`, `close_bots`, `loss_limit_bots`) is
     **Earlier bots** (`owner: "earlier_bots"`, and `bot` names which). Earlier bots is read-only: it holds history,
     never a new order. Claude's past trades stay Claude's (origin `claude`). Nothing in the ledger is rewritten.
   - **Sim gets the same books and rules as Paper.** Its scratch account still unwinds on a rewind; the books are
     replayed with it.
   - **Live is unchanged.** Every Live fill is yours. Claude and the brain never trade Live.

3. **A trader's stock is its own.** A stock is a trader's while it holds shares there or has an entry working. Nobody
   else opens or adds to it -- you, Claude or the brain -- refused in words: "XLAB is the brain's: nobody adds to
   another trader's stock." This is Claude's rule from ADR 068 decision 6, now everyone's. It replaces ADR 069's
   "bots stay out of yours" and "you may join a bot the same way". No two traders ever hold one stock, so nobody can
   hold the other side.

4. **While Claude or the brain is On, its stock is not yours to trade.** Your Buy, Sell, Cover, Flatten and the exit
   pair on its stock are refused: "XLAB is the brain's. Switch the brain off to close it yourself." Cancelling your
   own orders always goes. KILL and Freeze all orders still act on every book.

5. **One On / Off switch each for Claude and the brain.** It sits on the trader's header pill.
   - **On** lets the trader send orders. It is refused, with the reason under the pill, on Live, after the trader's
     day stop and after its flat-by time.
   - **Off sells nothing and asks nothing.** The trader sends no new order. Its unfilled entries are cancelled, and so
     are Claude's armed breaks and its reflexes. Its exits (the stop and any targets) keep resting. Nova's guard
     stops judging the stock, and its open position is **handed to you**.
   - Each switch is Off at 04:00 ET every morning. Within the day it survives a backend restart, so a restart never
     hands a trade over by itself. Spend arming still never survives a start (ADR 018).
   - The switch is the operator's alone: Claude cannot turn itself on, and the phone cannot flip it (ADR 070).
   - Claude's seat (its claim, lease and lane) is apart from the switch. Off does not end the seat, and the seat
     still reads and moves its lane.
   - **A handed trade stays yours to close until it is flat.** Turning the trader On again does not take it back:
     the trader stays out of that stock until it is flat, and nothing changes hands under you mid-trade.

6. **Your close of a handed trade is "closed by you", and the P&L stays on the trader's record.** Your Sell, Cover,
   Flatten and the exit pair close a handed position after your own shares, first cancelling that trader's resting
   exits in the stock. The fill is stamped `closed_by: "you"`. The trade stays on the trader's book, journal and loss
   line: "You closed the brain's 200 XLAB at 4.51 · +$38.00 on the brain's record." A short reads "You covered the
   brain's short". You can close a handed position but never add to it (decision 3).

7. **Limits in Settings, one column per trader.** Settings has one column each for You, Claude and The brain: daily
   loss limit, max shares, risk a trade, budget and flat by.
   - **Claude and the brain** start with Claude's numbers today: a $500 daily loss limit, 1,000 shares, $150 between
     entry and stop, a $25,000 budget and flat by 15:55 ET. Claude's code constants move into this setting.
   - **The budget** is the trader's open shares at the mark plus its working entries at their limits, the sum ADR 069
     counted for all the bots together, now one per trader. ADR 069's shared $25,000 bots' budget goes.
   - **Flat by** is never later than 15:55 ET: neither trader holds overnight. At its flat-by time Nova closes the
     trader's shares, as at 15:55 for Claude today.
   - **Your column** shows your existing settings in place: the You loss line and your own order size limit
     (ADR 064). Budget and flat by do not apply to you.
   - **Long only.** The brain starts long only, like Claude. A short for either needs its own decision.

8. **Four loss lines: account, you, Claude, the brain.** The Account line stops everyone, Claude included (ADR 068's
   exception goes). Each trader's line stops only that trader's entries, and its Auto sell sells only that trader's
   shares opened today (origin `loss_limit_claude`, `loss_limit_brain`). Each AI trader's line is its day stop:
   Claude's separate -$500 in code goes. At its day stop a trader reads **Done for today**: no new entry until
   04:00 ET, its open trade keeps its exits, On is refused, and Off still hands its trade to you. The Bots line goes.

9. **The strategies watch on Level 1, everywhere.** No strategy sends an order on any venue, Sim included. Flat top
   1m / 5m, the 5-minute setups, the first pullback, the pullback dip, the ABCD, trend lines and levels all keep
   forming setups from bars and Level 1, keep drawing on the charts as today (setups, scores, what price did next),
   and write each setup to one feed the brain reads: stock, setup, score and time.
   - Level 2 and the tape are read only on a lane's stock, opened by you, Claude or the brain.
   - The first pullback's tape gate (GO / WAIT / VETO / BLIND) comes out; its trigger forms on Level 1.
   - The flush exit becomes a Level 1 signal (a fast drop on Level 1's last and day volume). It is watch-only.
   - `BOT_NO_DEPTH_LINE` no longer applies to a strategy.
   - Per-strategy Off / Eyes / On goes, with each strategy's bot rules (grades, setups a stock a day, bot window) and
     the read-out counts. A stored level reads as watching. The chart's Eyes switch (ADR 044 decision 8) stays.

10. **The brain's door and lane.**
    - The bot API (`/api/bot/action`, already keyed by `brain_session_id`) becomes the brain's order door. Every order
      is stamped origin `brain` and passes the same gates as every order: the padlock, Freeze all orders, the loss
      lines, buying power, ADR 045's view gate, and a live Level 2 on its stock through lane 3.
    - The brain trades Paper and Sim only. `execution.venue_door` refuses any `brain` send to Live in words, as it
      does `claude`'s. The brain may arm Paper or Sim as an agent (ADR 018), never Live, and never over a padlock the
      operator locked.
    - **Lane 3 is the brain's** (`owner: "brain"`), always, even before it trades. It holds the one stock the brain
      names ("the brain wants X", with a reason). There is no rate limit and no minimum hold. ADR 071 decision 6 and
      amendment 1 (the bots' setup picker) go. Recording follows lane 3 as it does now.

11. **The screens follow mockup v1** (`F:\Nova\design\brain-switches\v1`, approved as drawn):
    - The header's Bots key goes. Claude's pill stays and the brain gets a twin pill and panel, each with its On / Off
      switch. Clicking the words opens the panel.
    - There is no Bots page, and the Bots entry leaves the left rail. The TraderTV hosts' page (today Bots >
      LiveTrader Bots) goes back on the rail as **TraderTV**: the hosts' rows, positions and P/L as today, with the
      bot parts of each card removed.
    - Settings > Loss limits becomes one column per trader (decision 7).
    - Every split reads **All / You / Claude / The brain / Earlier bots**: positions, the Account page, the journal,
      the calendar, Reports and the loss lines.
    - Gone from the screens: Strategy Bots and LiveTrader Bots, every per-strategy Off / Eyes / On and "On -- the bot
      trades these", the bot window, grades, setups a day, read-out collecting, the tape gate's GO / WAIT / VETO /
      BLIND, the bots' budget card, Close on a bots' row, Stop Claude (sells), Take Claude's line and the "Bots'
      trades" loss line, and the Who trades switch.

12. **Retired, kept readable.** The strategy bot's sends, Auto-entry, the Live Trader (fully: it trades nothing and is
    not wired into the brain), the Who trades switch (`/api/stock-mode`: Auto-entry, Approve, Nova takes the exit),
    the bots' budget (`owners-budget.json`), `POST /api/owners/close-bots`, the Bot switch and family keys, Stop
    Claude and Take Claude's line. The bot audit stream and every old origin's label stay
    readable. A retired bot's shares still open at the upgrade are handed to you, like a takeover, and stay on
    Earlier bots' record.

## Data

The confirmed shapes are in `architecture/schema/traders.md` ("Three traders"), with the account and history in
`recording-and-replay.md` ("Three traders' books"), the lines in `loss-limit.md` ("Four lines"), the Reports tab in
`journal.md`, the origins and refusals in `execution.md`, Claude's switch in `agent-trader.md` and the strategies and
the brain in `bot.md`. In short:

- `owner` is `you` | `claude` | `brain` | `earlier_bots` everywhere it is read: positions' `by_owner[]`, order rows,
  fills and their `parts[]`, the account's `books`, the history's `daily[]` and `equity[]`, and the journal's `owner`
  column. `bot` stays, only for Earlier bots. A fill adds `closed_by` (`you` | null).
- Refusals at the door on Paper and Sim: `OWNERS_TRADERS_STOCK` (decision 3), `OWNERS_TRADER_ON` (decision 4),
  `OWNERS_BUDGET` (a trader's budget), `OWNERS_NOT_YOURS` and `OWNERS_OTHER_SIDE` as before. `OWNERS_BOT_STAYS_OUT`,
  `OWNERS_BOTS_BUDGET` and `OWNERS_NOTHING_TO_CLOSE` retire.
- The switches and limits: `GET /api/traders`, `PUT /api/traders/{claude|brain}/switch {on}` and
  `PUT /api/traders/{claude|brain}/limits`. The files are `trader-limits.json` (the setting) and
  `trader-switches.json` (today's state). The owner is a new package, `backend/traders/`. `backend/owners/` keeps
  the books and the rules.
- `loss-limit.json` goes to `schema_version` 3: `limit_usd`, `you_usd`, `claude_usd`, `brain_usd`. A version 2 file
  reads with its Account and You lines unchanged, and Claude's and the brain's lines at $500. Its `bots_usd` is
  dropped, and the answer says so.
- Execution origins add `brain`. Nothing sends `bot`, `auto_entry`, `bot_api`, `live_trader` or `close_bots` again;
  their rows keep their labels.

## Scenarios

| Scenario | What happens |
|---|---|
| The brain holds 200 XLAB and is On; you press Sell | Refused: "XLAB is the brain's. Switch the brain off to close it yourself." |
| You switch the brain Off | Its unfilled entries are cancelled; its stop keeps resting; XLAB is yours to close. |
| ... then you Sell 200 XLAB at 4.51 | The brain's stop is cancelled first, then your Sell fills. The trade reads "The brain · closed by you", +$38 on the brain's record. |
| ... or the brain's resting stop fills first | The brain's own stop closed it; nothing reads "closed by you". |
| ... or you switch the brain On again before closing XLAB | XLAB stays yours to close; the brain stays out of XLAB until it is flat. |
| You hold RUNR; Claude wants RUNR | Refused: RUNR is yours. |
| Claude holds RUNR and is Off; you press Buy | Refused: nobody adds to another trader's stock. |
| You have a buy resting on SSII; the brain names SSII | Lane 3 moves to SSII; the brain's entry is refused while your order works. |
| Claude's day reaches -$500 | Done for today: no new entry, its open trade keeps its exits, On is refused until 04:00 ET. |
| The Account line trips | Every trader's new entries stop, Claude's and the brain's included. |
| 15:55 ET with the brain On and in a trade | Nova sells the brain's shares (its flat-by time). |
| 15:55 ET with a handed trade | It is yours: the close-of-day reminder names it, and a short is covered by the day cover as yours are. |
| KILL | Every share closes, each holder's into its own book. |
| The desk is on Live | Every fill is yours; Claude's and the brain's On are refused. |
| A Sim replay | The same three books and rules as Paper; the strategies only draw. |
| A strategy's first pullback triggers off every lane | It forms on Level 1, draws, and joins the brain's feed. Nothing is bought. |
| A past Paper day with Live Trader trades | Read-only under Earlier bots; Claude's trades that day read as Claude's. |
| You hold SOFI with Nova's exit resting at the upgrade | The exit stays resting as your own order; Nova no longer moves it. |

## Build order

Agreed by the operator, 2026-11-13: one PR each, and each carries the screens its own wire needs, so no merge leaves
a control that does nothing or reads wrong.

1. **ADR and schema** (this change).
2. **The strategies watch on Level 1:** decision 9, the retired senders (decision 12, the Who trades switch
   included), the Bots page, its rail entry and the header Bots key gone, TraderTV back on the rail. First, so the
   books never have to handle a bot that still trades (the operator, 2026-11-13: "Retire the bots first").
3. **Books, rules and the switches:** three books and Earlier bots, owners on Sim, decisions 3-6, the per-trader
   budget, every split reading All / You / Claude / The brain / Earlier bots, and Claude's pill with its switch.
4. **Limits and loss lines in Settings:** decisions 7-8, the four lines, one column per trader, Claude's code limits
   moved into the setting.
5. **The brain:** decision 10, lane 3 and the door stamped `brain`, the brain's pill and panel.

## Amendment 1 (2026-11-17): the brain's door is its own, on Paper first

The operator, 2026-11-17, on the first trained brain: "deploy it on paper trading please! i want it to be fully
automated", then "I also don't see the 'Brain' on the header, we need that for easy enable/disable.. and i dont see
it on level 2 working yet." Build order 5 is built ahead of 4, with three changes to decision 10:

- **The door is `/api/brain/*`, not `POST /api/bot/action`.** The bot API's kinds were the bots' hotkeys (a market
  buy sized by a sleeve, a percent of the position), gated by lists, levels and an Activate that all retired. The
  brain needs what Claude's seat has: a limit entry with its stop inside the trader's limits, a stop move, a close.
  `/api/bot/action` stays closed; `bot.md` "The brain's door" holds the routes.
- **Paper first.** The door refuses off Paper (`BRAIN_NOT_PAPER`). Sim needs the replay clock in the day stop and
  flat by; it follows.
- **The day stop is a code constant until build order 4** (`BRAIN_DAY_STOP_USD`, -$500, as Claude's is), read on the
  brain's own book. Its limits come from `trader-limits.json`'s defaults until Settings writes them.

Unchanged: the switch is the operator's alone and reads Off every morning at 04:00 ET; the brain never trades Live.

## Amendment 2 (2026-11-17): the brain turns itself On each trading morning

The operator, 2026-11-17, the evening the pill first showed: "Make sure the brain wakes up by itself. Right now, I
cannot turn it on. It says it is past the brain flat by the way. It can turn on tomorrow. Make sure it's an auto
turn-on, and if i turn it off, it just honor keep honoring its schedule". Decision 5 changes for the brain only:

- **The brain's switch turns On by itself once each trading day**, from 04:00 ET, at the first moment On is not
  refused (Live, its day stop, past its flat by) and nobody has set the switch that desk day (`traders.wake`). No
  weekend or NYSE holiday wakes it. The 04:00 ET rollover still writes it Off first, handing what it held.
- **Your press that day is the last word until the next morning.** Off does what Off always did and stays Off; the
  next trading day's 04:00 ET turns it On again. That is the schedule, and Off never ends it.
- **Claude's switch is unchanged**: Off every morning, On by your press alone.
- `NOVA_BRAIN_WAKES=0` in `.env` ends the schedule; the switch is then your press alone. The operator's words above
  are the opt-in, so the schedule ships on; a setting on the desk for it needs its mockup first.

Unchanged: only you press the switch (Claude, the brain's program and the phone cannot); the brain trades Paper
only and never Live; a wake sends no order by itself -- the door's own checks stand before every entry.

## Amendment 3 (2026-11-18): while the desk is on Live, Claude and the brain pause

The operator, 2026-11-18: "Make sure when the brain is active, it doesn't activate it on live account. those
operations are separate ... live means this is real money, i want it to be independent". Shown what is built and
three choices (pause as now, keep trading Paper in the background, switch Off on the way to Live), they chose
**pause, as now**. Decisions 5 and 10 are unchanged; this says what a pause is:

- **No new trade.** While the desk is on Live an AI trader opens nothing: its door refuses (`BRAIN_NOT_PAPER`,
  Claude's own), `execution.venue_door` refuses its origin off Paper, and nothing of its may name Live. Its switch
  stays as it was; going to Live never switches it Off and never hands a trade over.
- **Its open Paper trade stays its own.** The stop and target keep resting and fill on Paper, its close and cancel
  go, and flat by still sells.
- **It may raise its own stop** (new). A raise of the trader's own resting stop on Paper goes whatever the desk
  shows, like its close: it only ever takes risk off. The door checks it is that trader's own stop, on a stock not
  handed to you, and that the price is higher (`execution.stop_raise`, `execution.md`). Before this a stop raise
  was refused while the desk showed Live.
- **The lanes do not move.** Lane 2 stays Claude's and lane 3 the brain's on every venue (ADR 071); your lane is
  yours on Live as on Paper.
- **Back on Paper it carries on.** The venue change disarmed the desk (ADR 018); the brain arms Paper itself as an
  agent, never over a padlock you locked.

Rejected: the brain trading Paper while the desk is on Live (Paper would need its own arming, apart from the
desk's latch, and its orders would share the door with Live's), and Live switching the traders Off (it hands a
Paper trade to the operator while they trade real money).

## Amendment 4 (2026-11-18): the pause has no gaps, and the brain's way to Live is written down

The operator, 2026-11-18: "Okay, but eventually we want the brain to work on live." Then: "I want to fill out these
gaps right now ... we don't have to wire the brain to live yet ... we only have 3 spots to level 2 ... When we switch
to live, it needs to maintain that lane and reconfigure itself to where does it make sense to place a trade or not."
Asked how the brain's Live money would stay apart from theirs, they chose **one account, two books**.

**The pause, completed.** An AI trader opens trades on one venue (`TRADER_VENUE`, Paper). While the desk shows any
other venue, Live or Sim, it is paused (`backend/traders/pause.py`, `traders.md` "Paused"):

- **Leaving Paper cancels its unfilled entries on Paper** (source `cancel_working`, code `TRADER_PAUSED`). An
  entry's waiting exits go with it; the exits of shares it holds keep resting. Before this a buy still waiting on
  Paper could fill after the desk went to Live, opening a position during the pause. Each cancel is on the venue
  switch's `left` (the desk's notice) and on the trader's stream.
- **The pause is said.** `paused: {reason, venue, text}` on `GET /api/traders`, `GET /api/brain` and
  `GET /api/agent/trader`, and one line on the trader's stream when it starts (`paused`) and ends (`resumed`).
- **Its figures are its own account's.** A trader's position, day and budget read Paper whatever the desk shows.
  Before this they read the desk venue's account, so on Sim its open Paper trade vanished from its pill.
- **The padlock is said.** The brain's `why_not` names a padlock you locked (`BRAIN_PADLOCK`); before, its arm was
  refused in words only to its program.
- **The lane stays.** Unchanged from Amendment 3 and ADR 071: lane 2 is Claude's and lane 3 the brain's on every
  venue, and the brain reads `venue`, `paused` and `can_enter` to know whether a trade makes sense where the desk is.

**The way to Live (a plan; nothing here opens Live).** Paper is a stage, not the end. Each step needs the operator's
word, and Invariant #7 and this ADR are changed before any code:

1. **Proof on Paper:** the brain's Paper results match its backtest (the operator's bar, 2026-09-22).
2. **One account, two books on Live** (chosen 2026-11-18): every Live order of the brain is stamped as its own and
   booked to its own book, as on Paper. Live keeps no books today (the owners' rules run on Paper and Sim only).
3. **Its own Live limits,** set by the operator: size, budget and day stop. Live arms only with the operator's PIN;
   the brain never arms Live itself.
4. **The locks, each opened on purpose and for the brain only:** `traders.switches.on_refusal` (`TRADER_LIVE`),
   `TRADER_VENUE` / `BRAIN_VENUE`, and `execution.venue_door` (`wrong_venue`, `_live_close_refusal`).
5. **Not decided:** what turning the brain On for Live does to a trade it still holds on Paper. Proposed: the
   Paper trade runs to its own exits on Paper, and the brain starts flat on Live.

## Amendment 5 (2026-11-18): the brain's lane also reads Nasdaq's own book

The brain was trained on one exchange's own order book. The Level 2 every lane holds is IBKR's mix of every
exchange, ten rows a side; on the brain's stocks of 2026-11-18 Nasdaq had about one of those rows a side, so the
book the brain needs cannot be read off it. Shown a mockup of what the Level 2 pane on the brain's stock could
show, the operator, 2026-11-18: "i can tell where the brain is from the header, why do we need this?" So nothing
on the screen changes.

- **One more line, the brain's alone.** While the brain's lane is on a stock, Nova also asks IBKR for that stock's
  book on Nasdaq itself (`Stock(sym, "NASDAQ")`, `isSmartDepth=False`, 20 rows a side; `backend/ibkr/venue_book/`).
  Three read-only tests on the Gateway, each with the operator's yes (2026-11-18): the rows arrive in price order
  and never crossed; IBKR serves it beside the all-exchange line of the same stock, which keeps running; it works
  for a stock listed on AMEX.
- **It is a book of its own.** Nothing that reads the all-exchange book reads it: your Level 2 pane, Paper fills,
  the book watcher, a print's side, the view gate and the recordings are unchanged, and the brain's lane keeps its
  all-exchange Level 2 and Time & Sales as decision 10 says. The frame "The brain's line · you share it" stays true.
- **A lane's own line comes first.** IBKR gives three Level 2 lines. The Nasdaq book takes one only while one is
  free: with three different stocks on the three lanes there is none, the book waits and says so
  (`nasdaq_book.error`), and it ends before a lane's own line is asked for. It never costs you or Claude a line.
- **Where it is read.** `GET /api/ibkr/lanes` `brain.nasdaq_book`, and `WS /ws/ibkr/venue-book/{symbol}`, which only
  joins (`market-data.md` "The brain's Nasdaq book"). No pane shows it.
- **Not decided here:** the brain deciding anything from this book. It stays watch-only until a version trained on
  the desk's own inputs passes its bar.

## Amendment 6 (2026-12-22): long only is the door's own rule, and a close covers too

Decision 7 says Claude and the brain are long only, and until now only their own order forms kept it: each sends a
BUY and nothing else. The operator, 2026-12-22: "shorts are dangerous". So the rule moves to the one door every order
passes, and the brain's seat stops assuming that what it holds is a long.

- **The door refuses a short from either AI trader** (`TRADER_LONG_ONLY`, `traders.door`), On or Off, on every
  venue, whatever sent it. Opening that takes an amendment here first, as decision 7 already says.
- **A close closes what is there.** The brain's close and its flat by sold shares held long and passed over a short:
  they cancelled its buy stop, bought nothing back and answered that they had closed. Now a long is sold and a short
  is bought back, as the day cover and the loss lines do. No way to that state is known; the seat no longer depends
  on it.
- **The stream says a short in words** ("Sold short 500 XLAB", "Bought back 500 XLAB; flat"). A short bought back
  used to fail that pass of the brain's watcher, which lost the line and skipped flat by until the next pass.
- **Its stop still only moves up**, so a short's buy stop cannot be moved through the brain's door at all.

## Consequences

- Each trader's record is its own, and a takeover never moves P&L between records.
- You cannot trade a stock Claude or the brain is in while it is On. Off is one click and sells nothing.
- No strategy trades on any venue. Their setups still draw on the charts and reach the brain.
- Claude's -$500 and its other limits become settings, and the Account line now stops Claude too.
- Sim's books now split like Paper's. A replay's P&L still never counts on a loss line (ADR 056).
- Approve and Nova takes the exit retire, so the parts of #604 and #606 (one manual order contract) that rest on
  them need re-scoping when that package is next worked.
- `auto_live` stays NO-GO. No venue or arming rule changes. Neither Claude nor the brain trades Live, and Invariant
  #7's gates are unchanged.

## Rejected

- **Keeping per-strategy trading switches**, or any strategy trading on its own: none makes money alone.
- **Wiring the Live Trader into the brain:** the operator retired it fully.
- **Off selling the trader's shares**, or cancelling its stop: Off hands the trade over untouched (mockup choice 1).
- **A small Bots page for the two traders:** the pills in the header are their home (mockup choice 2).
- **The trader taking a handed trade back when switched On:** the operator chose that it stays theirs until flat.
- **Keeping Sell = Nova** (Approve and Nova takes the exit) as your own orders: the operator retired it with the bots.
- **Moving the P&L of a closed-by-you trade to your record:** it would make a trader's record read better or worse
  than its own decisions.
