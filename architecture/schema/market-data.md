# Data schema: Market data: prints, tape, feed gaps, L1 lines, session end, chart bars

Part of `AGENTS.md` §3 (Data Schema), which indexes every file in this folder. Owners: backend/ibkr/, backend/sale_conditions.py, backend/chart_bars.py, backend/chart_events/. Same law as the constitution: a wire or persisted shape changes here first, in the same commit as the code (Invariants #1 and #5).

## Prints that set a price (operator report, 2026-09-23)

Each live AllLast print on `/ws/ibkr/tape/{symbol}` gains two fields, and so does each Session Record print row: `unreported: boolean` (IBKR's `tickAttribLast.unreported`) and `sets_price: boolean`. `sets_price` is false when IBKR flags the print unreported, or when its sale conditions carry a code that never moves the consolidated high / low / last:

- `C` cash, `H` price variation, `I` odd lot
- `M` / `Q` official close / open, `N` next day
- `P` prior reference, `R` seller
- `U` extended hours out of sequence
- `V` / `7` contingent, `W` average price
- `4` derivatively priced, `9` corrected close
- `Z` sold out of sequence: a trade reported late, minutes to hours after it traded. The SIP lets it widen the official high / low but never move the last, and IBKR's bars and Massive's minute bars leave it out. A candle would draw it at the time it was reported, not when it traded. CPIX 2026-03-27: a 144-share print at $3.935 traded at 09:30 and reached the tape at 16:39, against a day whose other trades topped at $3.23 (amendment 2026-10-11).

The owner is `backend/sale_conditions.py`; the codes live in `constants_tape.py`. Time & Sales shows every print, and dims one that does not set a price with the reason in its tooltip (#543). A Sim capture replay's prints on `/ws/ibkr/tape/{symbol}` -- the seed a socket gets on open or a scrub, and the stream as the playhead moves -- carry the same two fields, from the recorded row (`sale_conditions.tape_flags`). Every candle Nova builds from prints uses only the prints that set a price, volume included, because IBKR's own TRADES bars count the same prints. That covers the Trader's client 10Sec bar, `ibkr/tape_10sec`, the archive 1m builder, the recorder's bar buckets and a capture replay's print-built candles. A row without the fields (an older recording) is judged by its conditions. A Session Record replay draws every candle from its prints and never from the bar buckets stored beside them (#535, operator decision 2026-09-23): recordings made before this rule stored buckets built from every print, and `replay_load.counts` no longer lists `bars_10s` / `bars_1m` / `bars_5m`.

Practice fills follow the same rule (#511): on Paper, and on Sim at the live edge, the practice broker's newest-print last and its resting-order matcher read only the prints that set a price, and so do a capture replay's last and matcher. The live tape archive (`l2.db` `tape_trades`) adds a nullable `unreported` column (IBKR's flag) beside `conditions` for this; a row stored before it is judged by its conditions. It also keeps nullable `bid` / `ask`: the top of book the print met when it arrived, which a practice short under SSR reads at its fill (ADR 048); a row stored before them has neither, and such a short keeps resting. A historical download already excludes IBKR's `unreported` prints.

**Print times (#563).** ib_async 2.1.0 stamps each AllLast tick with the moment its message reached Nova (`Wrapper.lastTime`) and throws IBKR's own `time` argument away. A live print's `time` / `ts` is that arrival time, and it says so: `ts_source: "receive"`. IBKR's whole epoch second for the print rides beside it as `exchange_ts: integer | null`, on each live print on `/ws/ibkr/tape/{symbol}` and on each Session Record print row; `ibkr/tape_exchange_time.py` keeps the `time` argument with a thin override of `Wrapper.tickByTickAllLast`, installed on the IB that opens the tape line. `exchange_ts` is `null` when the override did not see the tick. Prints stay ordered by arrival, because the books they are classified against are arrival-timed too. Rows recorded before #563 say `ts_source: "exchange"` but hold arrival times as well, and carry no `exchange_ts`; they load as they are and are never rewritten. `l2.db` `tape_trades` and the archive keep no `exchange_ts`.

**A Time & Sales row shows when the trade happened (ADR 045 amendment 2026-11-06).** Its Time is `exchange_ts`, arrival only when that is missing. Rows stay in arrival order, so a tape running behind shows as old times arriving now.

**A 10-second candle has one clock and one writer (#721; operator report 2026-10-05: "two candles drawing
together ... the previous candle should never move").** Built from prints -- the Trader's client bar
(`chart/barsStore.upsertTapePrint10SecBar`) and the backend's `ibkr/tape_10sec` -- a candle is keyed by
IBKR's own second for each print (`exchange_ts`, arrival time only when it is missing), the clock IBKR's own
10-second history uses, so a history fill moves no candle the tape drew. Arrival time had built 51-97% of the
day's candles differently from IBKR's, and trails IBKR's second by 0.6 s at the median, up to 9 s. IBKR
delivers prints in the order of that second: 1,219,396 October prints, none out of order. So a candle never
takes a print after the next one opened. The backend flushes a quiet bucket `TAPE_10SEC_FLUSH_GRACE_SEC`
after its ten seconds, and neither side reopens a closed candle. The 10-second pane's forming candle is the
tape's while the tape delivered a print within `CHART_10SEC_TAPE_OWNS_MS` (`chart/useChartLiveTrade`,
`tapeOwns10Sec`). The ticker's `trade_update`, stamped with Nova's clock when the Level 1 tick lands, opened
the next candle while prints still filled the last one, and now paints it only when no tape feeds it (Time &
Sales hidden, lent or silent). Minute candles and Sim replays keep their clocks.

The L1 last every quote reader takes (`ibkr/ticks_handler.py`) is IBKR's Last (tick 4, or 68 delayed). It is never the RTVolume or AllLast price that ib_async also writes into the one `ticker.last` it keeps per contract. A line that has not yet delivered a tick 4 falls back to `ticker.last`.

**The prior close is not a trade (#541).** Before a line's first trade its price is IBKR's prior close (tick 9), flagged `quote_quality: "close_fallback"`. Scanner rows show it as such; nothing else takes it as a trade: no live 1-minute candle (`ibkr/l1_minute`), no HOD Momo trade or L1 archive tick, no `trade_update` to a chart tip, no HOD enrichment price or change, and `snapshot_quotes` rows carry the same flag. `ibkr.ticks.last_quotes` rows add `quote_quality` and `last_trade_ts` (IBKR's Last Timestamp, tick 45 / 88, epoch seconds, `null` when IBKR has not sent one); a quote change keeps a line fresh but is not a trade. The ticker snapshot (`ticker_ibkr.fetch_ticker_snapshot_ibkr`) answers `latest_trade: null` and `daily_bar: null` before today's first trade (the prior close stays `prev_close`), stamps `latest_trade.timestamp` with the trade's own time (a stored bar's minute, a row's quote time, `null` when unknown -- never "now"), takes a stored 1-minute bar only from today's Eastern date, and reports an unknown volume as `null`, never `0`. When nothing else has a price its own IBKR read, like the ticker-detail backstop's (`ibkr/reprice.py`), is a line held for a moment (`ibkr/brief_lines.stock_quotes`, ADR 054; timed `ticker.cold_quote` and `ibkr.detail_reprice`), not a snapshot: a stock's quote there is its last trade, else the prior close with the same `close_fallback` flag, and with fewer than `IBKR_BRIEF_MIN_FREE_LINES` lines spare there is no read.

**Level 2 books are Nova's own (#540).** ib_async 2.1.0 keeps each side of a depth book in a dict keyed by row: an IBKR insert overwrites the row instead of shifting the rows below it, a delete leaves a hole, and a row inserted after a delete lands at the end, so `ticker.domBids` / `domAsks` fell out of price order (GRML 2026-09-22: 466 of 111,116 recorded books, 269 with a first bid or ask that was not the best). `ibkr/depth/book.py` keeps each line's book from `ticker.domTicks` with IBKR's row rules, reset on every depth request and on IBKR error 317 (depth reset); every Level 2 reader -- the ladder, Session Record quote and L2 rows, the tape gate, Time & Sales sides -- gets that book. A kept book found out of price order is sorted and logged once per line. Books recorded before this are read best-price-first (`sim/capture_player.book_at`, `l2/recall.book_before`); quote rows recorded from them are not rewritten. **Each venue shows once at a price (#1133).** IBKR moves rows by rewriting each one with its neighbour, and ib_async hands Nova each TCP read's operations as they arrive, so a read that ended mid-move showed one venue's order on two rows for a book (SPCX 2026-10-21: a 15,210-share bid read 30,420). The kept rows stay IBKR's; every reader gets `DepthBook.shown()`, which keeps a venue's row once at a price -- the one IBKR wrote last. How the book watcher reads older recorded books: `book-watch-and-luld.md`, "One order shown twice is not a pull".

## The tape archive never stops writing (operator report, 2026-09-24)

Owner `ibkr/tape_sink.py`. The L2 tape archive writer (`l2.db`
`tape_trades`, the prints Paper resting orders fill on) takes up to
`TAPE_RECORD_BATCH_MAX` prints per transaction off a queue of
`TAPE_RECORD_PENDING`. It **never latches**. A full backlog sheds the prints it
cannot hold (`backlog_full`) and a failed write loses that batch
(`write_failed`). Either way the loss is counted and stated, and the writer
takes prints again as soon as it can. `/api/l2/status` `tape.writer` is
`{error: string | null, pending, written, dropped, losing: boolean, losses:
[{cause: "backlog_full" | "write_failed", since, until: number | null,
dropped, symbols: string[], first_print_ts, last_print_ts, detail}]}`.
`losses` holds the newest `TAPE_RECORD_LOSS_KEEP` episodes, with `until: null`
while an episode is still open. `error` states an open episode or one that
ended within `TAPE_RECORD_LOSS_RECENT_SEC` (it also carries a shutdown that
timed out). `dropped` counts every print lost in this process. The Paper
matcher (and Sim at the live edge) reads resting orders' prints only as far as
the writer's written-through mark (`Sink.written_through`: every print
stamped earlier is written or counted lost), so a print the writer reaches late
is read next pass. `/api/diagnostics` adds the `tape_archive` row (group
`practice`, `evidence: {writer, resting, blind, unwatched, symbols}`):
`fail` while an order rests on a symbol whose prints are not reaching the
archive (the writer is losing prints now, the line prints with nothing
archived for over `TAPE_RECORD_STALE_SEC`, or the symbol is not archived),
`warn` on a recent loss or a blind symbol with nothing resting, `off` with
nothing archived. Before this fix, the first full backlog shed every print
until a restart. On 2026-09-24 that left every Paper resting order unfilled
from 07:29 ET: an APUS SELL limit at 4.96 sat while APUS printed 5.00.

## When IBKR data stops arriving (#672, #673, operator report 2026-10-01)

"There was a moment of lag, and that entire graph stopped working. Time and sales stopped ... This should
never happen." At the open the desk PC's Wi-Fi re-authenticated five times. Each time no IBKR data reached
Nova for 4, 4, 8, 16 and 4 s, while both loops stayed under 15 ms. The silences matched Windows' WLAN log
(11004 -> 11005) to the second. Nothing on the desk said why: the header read "STALE 0S" before and after.
Then everything IBKR held arrived in one burst, stamped on arrival (#563).

- **The heartbeat** (owner `ibkr/feed_pulse.py`, constants `constants_feed.py`). The L1, tick-by-tick and
  depth handlers call `note()`. A **gap** is a stretch with no market-data message on any line for at least
  `FEED_GAP_SEC` (3 s), after a busy stretch: data in at least 80% of the 10 whole seconds before it, not
  counting seconds inside an earlier gap. It must fall inside 04:00-20:00 ET of one exchange day, and an open
  gap also needs the Gateway session ready. A thin feed, the 20:00 close or a disconnect is never a gap.
  Gaps live in memory only.
- **`GET /api/ibkr/feed`** answers `{schema_version: 1, now, connected, in_session, last_data_ts, silent_sec,
  gap: Gap | null (open), recent: Gap[] (closed, newest first, at most FEED_GAP_KEEP), rule: {gap_sec,
  settle_sec, busy_window_sec, busy_fraction}}`. A **Gap** is `{start, end: number | null, silent_sec,
  ongoing, cause: "wifi" | null, wifi: {state: "read" | "pending" | "unknown" | "off", drops: [{stopped,
  back}]}, text}`. Times are epoch seconds, and `text` is the gap in plain words.
- **Wi-Fi** (owner `ibkr/wifi_drops.py`, read-only). Windows' WLAN AutoConfig log is read on a worker
  thread with `wevtutil`, never on a loop. Each 11004 "security stopped" pairs with the next 11005
  "succeeded". A drop that was down from 15 s before the silence to its end makes `cause: "wifi"`. A log that
  cannot be read is `unknown`, never "no drop"; off Windows it is `off`.
- **The desk** (`ibkr/feedPulse.ts`, `ibkr/feedPulseStore.ts`) reads the route once a second while it
  shows. The header chip reads **NO DATA 9s** (red) while a gap is open and **DATA GAP 16s** (amber) for 60 s
  after one closed, with `text` first on hover. Time & Sales' LIVE badge says the same. A replay desk leaves
  them out. The chip says **STALE** only when the newest scanner price is older than
  `SCANNER_PRICE_STALE_SEC`: an L1 subscription error with fresh prices (Error 101) is no longer
  "STALE 0s", and its words stay in the hover's scanner line.
- **The tape hold** (owner `setup_scanner/tape_gap.py`, pure). A live tape read reads `blind` with the gap as
  its reason when its window touches a gap. The gap runs from its last message to `FEED_GAP_SETTLE_SEC` (5 s)
  after the first one back. This covers the gate (`metrics.feed_gap`) and the flow reading (score `null`,
  `gap`, so no flush exit acts on a burst). A flow baseline starts again after a settled gap. The bot and
  Auto-entry skip such a trigger, and the skip line quotes the tape's first reason. Replays hand in no gaps.
- **`/api/diagnostics`** adds the `ibkr_feed_gaps` row (group `market_data`). It is `fail` while a gap is
  open, `warn` with the count and the longest in the last `FEED_DIAG_WINDOW_SEC` (30 min), naming Wi-Fi when
  Windows logged it, `off` while disconnected or outside the session, and otherwise `ok`.

## A Level 1 line IBKR refused (operator report 2026-10-05)

"Find out why 10 of the 50 after-hours rows never get a price." From 16:08 ET IBKR answered 176 Level 1
requests with Error 101 ("Max number of tickers has been reached") while Nova held 51-56 lines of its own: the
cap is the login's, and IBKR counts its other platforms against it (TWS and the API share it, per IBKR). ib_async 2.1.0 keeps a refused request
registered and hands it back to the next request for that contract, so the line stayed "subscribed" for good.
17 of the 50 After Hours rows had no price (INBS for 53 minutes), and Nova counted 76 of its 100 lines open.

- **A refused line is not open** (owner `ibkr/l1_refused.py`). Every Level 1 request id is kept with its symbol.
  Error 101 on a line's own id marks the line refused. It keeps its owners and handler (a Trader tab, the
  scanner, HOD Momo), but no longer counts as open, and is let go without a cancel (IBKR never opened it).
- **The cap Nova plans to.** The lines Nova held at the refusal become the cap (the fewest held within one
  burst of refusals). It rises by `IBKR_L1_CAP_RELAX_STEP` every `IBKR_L1_CAP_RELAX_SEC` without a refusal, and
  is forgotten at `IBKR_L1_STREAM_BUDGET`. The scanner plans within it, less the open lines no scanner or HOD
  owner holds (a Trader tab's own quote) and `IBKR_L1_STREAM_RESERVE`. Displayed rows come first and HOD Momo's
  other names get what is left, as before.
- **Asked for again.** The scanner's reconcile re-requests a refused line in place once its wait
  (`IBKR_L1_REFUSED_RETRY_SEC`: 15, 30, 60, then 120 s for refusals in a row within
  `IBKR_L1_REFUSED_RESET_SEC`) is over, and only while Nova holds fewer lines than the cap. A Trader tab's line
  goes first, then the displayed rows, then HOD Momo's.
- **On the wire.** `/api/ibkr/status`:
  - `reqMktData_lines` counts the open lines only;
  - adds `reqMktData_refused` (integer) and `reqMktData_cap` (`integer | null`, null while none is learned);
  - `reqMktData_remaining` is measured against the cap.

  The scanner subscription state (on `/ws/scanner` price patches) adds `refused: string[]` and
  `line_cap: integer | null`, and its `error` names the refused symbols. The desk shows that error in the
  header's scanner hover. The `market_data_lines` diagnostics row warns while any line is refused.

## Lines IBKR answers after Nova cancelled them (operator report 2026-10-13)

"my level2 no longer works". From 11:44 ET every Level 2 Nova asked for was refused with Error 309 ("Max
number (3) of market depth requests has been reached"). After the 13:17 backend restart Nova held no line,
and its first request was still refused: all 3 of the login's Level 2 lines were held outside the running Nova.
The desk PC's Wi-Fi answered requests in 2-10 s that day (the Gateway lost IBKR five times before noon).
Auto-record let a line go 0.75 s after asking for it, so its cancel reached IBKR before IBKR's answer. Five
Level 2 grants (IBKR's 2152 notice) arrived after Nova's cancel. A line granted that way stays held for the
rest of the Gateway's login, through Nova restarts. Four Time & Sales lines Nova cancelled kept streaming:
47,749 prints on request ids Nova no longer knew. IBKR refused Time & Sales 74 times (10190), against once
the day before. Meanwhile the ladder read "Waiting for book data…" for good, because Nova ignored the 309.

- **Nova never cancels a Level 2 request IBKR has not answered** (owner `ibkr/depth/release.py`; operator
  ask 2026-10-13: "create software where it's impossible for this to happen again"). Tested that evening on
  the live Gateway from a read-only client of its own (depth requests only): AMD's request, cancelled in the
  same instant, was granted 302 ms after the cancel and its line stayed held. A second cancel on the same
  connection and a disconnect both left it held; only a Gateway restart freed it. Every line cancelled after
  its grant was freed (MSFT, NVDA, TSLA, GOOGL, NFLX; AMD at 515 ms after a grant at 288 ms). Healthy grants
  took 232-1654 ms, past the 0.75 s release grace. Every `cancelMktDepth` goes through this module, and a test
  fails any other module that sends one (`test_only_the_release_module_sends_a_level_2_cancel`).
  - Granted (IBKR's 2152, a 317 reset, or depth rows on the request): cancelled now.
  - Refused (309, 10092): dropped from ib_async without a cancel.
  - Not answered yet: held, and cancelled the moment IBKR answers. Asking for the stock again takes the held
    request back (ib_async reuses a registered request).
  - While the session is not READY (IBKR's connection lost): nothing is cancelled. At READY, a held request
    whose socket dropped is forgotten, one IBKR lost with its data (1101) is cancelled only if it had been
    answered, and one IBKR kept (1102) waits on.
  - Request ids restart with every connection (291481 at 17:33, 291175 after the 17:49 Gateway restart), so an
    answer counts only while its ib_async request object is the request, and a cancel is remembered with its
    connection.
  - A 2152 on a request Nova cancelled on the same connection would be the rule failing: an ERROR that names
    the stock, counted in `late_grants`. Nothing is sent, since a second cancel frees nothing.
  - A cancel counts only once it was sent: Nova sends it first and lets ib_async drop the request after (its
    `Subscription.close` drops it even when the send raises); a send that fails stays held for READY. Each
    decision (read the request, cancel or hold, take back) runs under one lock, so a viewer asking again never
    reuses a request whose cancel is going out (PR #924 review).
- **Time & Sales lines IBKR keeps printing are cancelled again** (owner `ibkr/stray_lines.py`). Tick-by-tick
  has no grant message. A print on an id ib_async does not hold, later than `IBKR_STRAY_LINE_RECANCEL_SEC`
  after Nova's own cancel, is a line IBKR kept: cancelled again, and the print is dropped. At most once per id
  per `IBKR_STRAY_LINE_RECANCEL_SEC`; the first time is a WARNING that names the symbol. Whether that frees the
  line at IBKR is not proven (for Level 2 it does not).
  - Tape release is immediate, before or after the first print, including a quiet or never-printing
    request. There is no tape grant to wait for. Nova drops local ownership and attempts the SDK cancel;
    a refusal uses this same release path. Local removal and a sent cancel never prove broker capacity.
  - Cancellation notes belong to the SDK wrapper and connection start time, not just a request id.
    `/api/ibkr/status.stray_lines` adds bounded `cancellations` rows with `symbol`, `req_id`,
    `cancelled_at`, `cancel_sent` (null while dispatching), `cancel_error`, `last_stray_at`,
    `recancelled_at`, `recancel_sent`, and `recancel_error`. A failed send is a warning and a stated
    failure; even if the SDK removed its registration, release at IBKR remains unknown. Late prints
    stay dropped and retry sending at the existing bounded rate. No print means no late-print witness
    and no extra hold or timer-driven cancel. Failed re-cancels are rate-limited too. A new connection
    cannot inherit an earlier request's symbol, grace window or retry cooldown.
- **A refused Level 2 line is not open** (owner `ibkr/depth/handlers.py`). Error 309 on a line's own request
  ends the line without a cancel, since IBKR never opened it. Every viewer gets the socket's `error` frame
  with `evicted: true`, and the socket closes. The ladder shows the message and asks again on its refused
  backoff (`IBKR_DEPTH_REFUSED_RETRY_MAX_MS`), which grows 1, 2, 4, 5, 5 s: the socket's `subscribed` comes
  before IBKR's refusal, so it never resets the backoff; only a socket that subscribed and closed without an
  error does (on 2026-10-13 it did, and the desk asked every 1.2 s: BKYI 232 refusals in 275 s). The message
  counts Nova's own lines, and requests Nova let go but holds for IBKR's answer count as Nova's. With fewer
  than 3 between them, it says the rest are held in IB Gateway and that a Gateway restart frees them, and the
  backend logs that as an ERROR with the count. A socket that subscribed in the same instant reads the
  refusal (kept `IBKR_DEPTH_REFUSAL_KEEP_SEC`) instead of streaming beats. The frames a refused socket sends
  are kept in `frontend/src/ibkr/__fixtures__/depth_refused_frames.json`, written by the backend's own route
  test, and the desk's tests replay that file.
- **Shared tape admission (#674)** (owner `ibkr/tape_admission.py`, memory only). AllLast requests reserve
  one slot per distinct symbol before qualification, through the request and its cancellation dispatch.
  Pending qualifications and quiet active lines count independently of depth and recording slots;
  joining an existing symbol costs no extra slot. `IBKR_TAPE_MAX_LINES` is an optional positive integer
  account budget explicitly supplied in `.env`; absent, the limit is unknown, never the depth limit.
  A live request's 10190 learns a conservative local admission ceiling from the requests already sent
  when that request was made, excluding the refused request. It is not a measurement of account capacity
  or proof that other clients hold no lines. The smaller configured/learned ceiling governs automatic
  requests; operator requests retain the existing refusal healer and priority over automatic recordings.
  Automatic renewals retain that priority class, and cannot bypass admission as manual requests;
  a shared operator viewer retains operator priority on renewal.
  Failed qualifications, task cancellations and synchronous request failures return their reservation.
  A successful cancellation dispatch releases local admission; a failed send remains counted as an
  uncertain release until the connection generation changes. Neither outcome proves upstream release
  (the late-print behavior remains owned by #922). Session changes discard pending work and learned
  ceilings; lines IBKR kept on 1102 are counted again, and an old qualification/error cannot mutate a
  replacement line. The 16-second same-instrument guard is unchanged.
  `lanes.tape_capacity` (was `auto_record.tape_capacity`, ADR 071) reports `{limit: integer | null, source: "unknown" | "configured" |
  "refusal" | "configured+refusal", used: integer, pending: string[], active: string[],
  uncertain: string[], free: integer | null, error: string | null}` (invalid configuration refuses
  automatic requests with an explicit `error`). Known-full automatic work waits without opening a tape
  or depth line; same-symbol joins remain available when depth/recording budgets permit.
- **On the wire.**
  - `/api/ibkr/status` adds `stray_lines`: `{recancelled: {tape: integer}, last: {kind: "tape", symbol:
    string | null, req_id: integer, at: number} | null}`.
  - `/api/ibkr/status` adds `depth_release`: `{held: [{symbol, req_id, since, age_sec, answered: boolean}],
    counts: {cancelled, held, cancelled_on_answer, forgotten, taken_back}, late_grants: {count, last:
    {symbol, req_id, at, cancelled_at} | null}}` (memory only; every count an integer since the process
    started).
  - The depth socket's `error` frame is unchanged: `{type, symbol, message, evicted}`.

Lines stuck before this change stay stuck until IB Gateway logs in again (an IBC restart, or the 23:45
nightly restart). On 2026-10-13 at 17:48 ET an IBC restart freed all 3: VLO, AAPL and SPY were each granted
a book within 1.5 s afterwards.

## When one tape line goes silent (#722, operator report 2026-10-05)

"time and sale is fully frozen". At 09:35:42 ET the AllLast lines of SAIQ (a Trader tab) and VEEA (a Session
Record) stopped together while both books kept updating, with no IBKR error and no farm notice. SAIQ's Time &
Sales sat on its last print under LIVE until about 09:42; its socket's only frame was the idle `ping`. Level 1
kept arriving, so this is not a feed gap (above).

- **What the record shows (2026-10-09).** The lines were dead, not quiet. In `archive.db` the same stocks'
  Level 1 lines (`l1_ticks`: RTVolume 233 day volume, else tick 8) kept counting while the tape
  (`tape_ibkr`, and VEEA's Session Record) had no print: SAIQ 1,381 volume updates, +2,496,982 shares in the
  332 s to its next print at 09:41:14.184; VEEA 1,645 updates, +1,050,187 shares in the 574 s to 09:45:16.291.
  When the lines print, tape shares and Level 1 volume agree within 1-3%. Both last prints carry the same
  arrival, 09:35:42.388; the IB loop's delay stayed under 40 ms and Level 1 and depth handlers ran throughout,
  so the prints never reached Nova. VEEA's asks at 09:37:34 and 09:39:54 brought nothing back, even after
  SAIQ's original line recovered by itself at 09:41:14; VEEA's came back at 09:45:16, seconds after a new ask
  (the perf record's tape subscribes fall in the 5 s samples ending 09:45:13 and 09:45:18).
- **2026-10-13 premarket: every line at once, and history with it.** At 07:59:22 ET the lines of AIXI and
  SOXS (Session Records) and WBUY printed their last trades, and SCNI's Trader line, opened at 07:59:22.819,
  never printed (SCNI's Level 1 counted 200-370 updates a minute, `tape_ibkr` none, 07:56-08:04). In the same
  second IBKR's chart history stopped answering: every SCNI history request from 07:59:22 to 08:03 timed out
  at 12 s. IBKR said nothing until 08:03:22 (2105 `ushmds` broken, 2106 OK two seconds later); prints were
  back at 08:03:29. The Trader read LIVE over "Waiting for prints…" for 30 s, and its reading then named no
  other line, because the old `pipeline` matched last prints and SCNI had none.
- **2026-10-14: the same signature, and an order went through it** (ADR 045 amendment 2026-10-14). At
  09:24:08 ET IB Gateway lost IBKR (1100; the sixth that morning) and was back at 09:24:14 (1102, data
  maintained). At 09:25:11 GENK's, BEZ's and MXCT's lines printed their last trades (RAMZ's at 09:24:57) and
  IBKR's chart history stopped answering, while every Level 1 and Level 2 line kept updating: GENK's Level 1
  counted 1,224 updates, 2.83 down to 2.31, in the 194 s to its next print. IBKR reset its chart-history farm
  at 09:28:24 (2105 broken, 2106 OK) and GENK's and BEZ's lines printed 0.8 s later; RAMZ's, re-asked by its
  recording at 09:26:48, came back at 09:29:09. A Paper buy placed at 09:25:19 passed the order gate and sat
  unfilled for three minutes, then filled at once on the first print back.
- **The reading** (owner `ibkr/tape_silence.py`, memory only): `{schema_version: 3, state: "halted" | "dead"
  | "silent" | "quiet", since, last_print_ts, book_at, l1_trade_ts, halted, pipeline, notice,
  history_unanswered_since, text}` or `null` while the line prints.
  - The facts are the line's last print, its IBKR second and the line's opening
    (`tape_recording.producer_status`: `last_print_ts`, `last_print_exchange_ts`, `line_since`), when its
    Level 2 line last delivered a book (`ibkr/depth/state.last_book_at`), `halt_status.halted_now`, and the
    symbol's Level 1 trade clock (`l1_trade_ts`: the newest of IBKR's Last Timestamp, tick 45, and RTVolume's
    trade time, 233; ib_async writes AllLast prints into `ticker.last` but never into these).
  - `halted`: a halt prints nothing, so it is never read as a dead line.
  - `dead`: no print for `TAPE_SILENT_SEC` (30) while Level 1 reported a trade at least
    `TAPE_DEAD_L1_LEAD_SEC` (3) after the last print by IBKR's second (or after the line's opening or the
    reopening, on the desk's clock): the tape missed trades. With another line in the same silence
    (`pipeline` not empty) the same proof reads dead after `TAPE_PIPELINE_DEAD_SEC` (10): two lines missing
    trades together is IBKR's tape, not a quiet name.
  - `quiet`: Level 1, updating within `TAPE_SILENT_BOOK_FRESH_SEC`, reports no trade since either; or, with
    no Level 1 trade clock, the book is quiet too or there is no Level 2 line.
  - `silent`: no Level 1 trade clock can tell, and a book came within `TAPE_SILENT_BOOK_FRESH_SEC` (10): the
    line may be down.
  - `pipeline` (dead or silent only, else `[]`): the other live tape lines, halted ones left out, in the same
    silence -- one tick-by-tick event, not this line alone. For a line that printed: those whose last print
    arrived within `TAPE_PIPELINE_SAME_SEC` (1) of this one's and that have printed nothing since. For a line
    that never printed: those silent since no later than `TAPE_PIPELINE_SAME_SEC` after it opened whose own
    Level 1 shows trades after their last print (the `dead` proof, line by line). `notice` (dead or silent
    only, else `null`): the newest farm or line notice that something stopped, from
    `IBKR_NOTICE_NEAR_SILENCE_SEC` before the silence began (`{ts, code, notice, farm, farm_type, message,
    symbol}`, below).
  - `history_unanswered_since` (dead or silent only, else `null`): when IBKR's chart history stopped
    answering, if that began from `IBKR_NOTICE_NEAR_SILENCE_SEC` before the silence on -- the send time of the
    first history request that timed out with no history answer since (owner `ibkr/history_answers.py`,
    memory only, fed by `ibkr/bars.py`). A second witness that the stall is IBKR's; IBKR's farm notice can
    come minutes later or never.
  - The silence counts from the newest of the last print, the line's opening and the last ping that found the
    symbol halted. Nothing here asks IBKR for anything. A line that turns dead or silent is logged once per
    silence and written to the perf day file as `{schema_version: 1, kind: "tape_silence", ts, symbol,
    reading}` (`architecture/schema/performance.md`).
- **Behind, not just quiet** (`tape_silence.missed_trades(symbol)`, memory only; ADR 045 amendment
  2026-10-14): `{since, last_print_ts, l1_trade_ts, text}` while Nova holds an AllLast line for the symbol on
  this IBKR session, it is not halted, and its Level 1 shows a trade `TAPE_DEAD_L1_LEAD_SEC` (3) after the
  line's last print (or opening) by IBKR's second -- the `dead` proof without `TAPE_SILENT_SEC`; else `null`.
  The order gate reads `tape_silence.behind(symbol)`, the same answer once it has held for
  `TAPE_PRINT_WAIT_SEC` (2) of reads in a row (amendment 2026-11-06): normal delivery trails IBKR's second by
  up to 1.7 s, so a print in flight lands first, and a line that stays behind, dead or late, still locks.
  Paper's resting fills (practice-fills.md) read `missed_trades`; `TAPE_STALE` (execution.md) reads `behind`.
- **The wire.** Each idle `ping` on `/ws/ibkr/tape/{symbol}` (every `TAPE_STREAM_HEARTBEAT_SEC` (1) without
  a print; it was 15, then 5 -- which let GENK's order through on 2026-10-14) carries `silence: reading | null`
  on a live line (`null` on a replay desk) and `gate: {code, text} | null`, the order gate's own answer for the
  symbol (`market_view.gate.desk_lock`, execution.md). While prints flow, `{"type": "gate", "symbol", "gate"}`
  goes out whenever that answer changes, checked every `MARKET_VIEW_GATE_SEND_SEC` (1).
- **The desk** (`ibkr/tapeSilence.ts`). The badge reads LINE DOWN 47s (red) for `dead`, SILENT 47s or HALTED
  (amber), or QUIET 47s (grey), counting on the desk's clock, with the backend's words on hover. For the
  first three, a short line above the rows says why; a dead or silent line with a `pipeline` says the tape
  stopped on those lines too ("No prints here or on AIXI since 07:59:22: IBKR's tape is down"). Any print
  clears it, and NO DATA on every line (#672) comes first.
- **A recording's line** (`capture/tape_watch.py`, `architecture/schema/recording-and-replay.md`) uses the
  same witness: Level 1 trades after the last print make it dead, Level 1 updating with no trade since makes
  it quiet (no ask), and a line in the same silence as others (`pipeline`: silent in the same second, or
  opened into their silence and never printed) is held, not asked for, until one of them prints again (`CAPTURE_TAPE_PIPELINE_HOLD_MAX_SEC` at most), then asked for if still dead. The Trader's own
  line also has a bounded recovery contract (`line_lending/tape_heal.py`): a `dead` reading starts one
  watch per symbol. Record holds delegate to the recording watchdog. Trader-only lines hold during
  a shared stall for at most `TAPE_RECOVERY_HOLD_SEC` (600); if it persists, they state the hold and
  leave the original line alone. Once a sibling prints or closes, a still-dead line is cancelled once
  through `tape_line`, preserving all viewer queues/references, and re-asked through `tape_stream`
  after its same-instrument guard. No extra line or recording is reclaimed for a silence alone.
  A print arriving without a re-ask ends the watch. Halts, quiet/uncertain readings, replay desks and
  changed IB sessions are excluded. A successful subscribe states only an attempt: an actual print
  within `TAPE_RECOVERY_VERIFY_SEC` (30) confirms return, otherwise the outcome says no prints returned
  and no further silence-driven cancellation is made until a print arrives. While that silence-driven
  re-ask is in flight (including its 15 s same-instrument guard) or waiting for a print to verify
  return (and after a failed attempt with no print), `tape_heal.unverified_reask` preserves the
  outage's `since`, `last_print_ts`, `last_print_exchange_ts` and `line_since` for `tape_silence.reading`,
  `tape_silence.missed_trades`, `tape_silence.pipeline_peers` and `/ws/ibkr/tape/{symbol}` pings (until a
  print marks the watch `resumed`): neither the guard nor an unverified subscribe clears `LINE DOWN` (even
  when a 10-29 s shared stall loses its sibling peer on recovery), alters pipeline peer matching or unlocks
  `TAPE_STALE`. Explicit refusals still use the existing cap-aware healer. The ping's optional
  `silence.recovery` is `{state, since, asked_at, text}`; `state` is `holding`, `delegated`, `waiting`,
  `attempting`, `failed` or `resumed`, and silence-recovery status frames carry `silent_recovery: state`
  and `silence_since` so every viewer (including one that receives the broadcast before its own first
  silence ping) keeps its existing print rows and `LINE DOWN` badge instead of turning into `ERROR`.
  None of these outcomes proves an upstream cure or changes order arming.
- **IBKR's farm and line notices** (owner `ibkr/farm_notices.py`, via `session_errors`): farm broken 2103 /
  2105 / 2157, OK 2104 / 2106 / 2158, inactive 2107 / 2108 (the farm is the text after the last colon, or
  after "upon demand." for the inactive pair), depth halted 316 and competing live session 10197 are each
  kept as `{ts, code, notice: "broken" | "ok" | "inactive" | "depth_halted" | "competing_session", farm,
  farm_type, message, req_id, symbol}`, the last `IBKR_NOTICES_KEEP` in memory, logged (WARNING when
  something stopped) and written to the perf day file as `kind: "ib_notice"`. Record and display only: a
  notice never disconnects, reconnects or restarts the Gateway, which would also tear down the order channel.
  `/api/diagnostics` adds the `market_data_farms` row (group `market_data`): `off` while there is no Gateway
  session (what the farms last said is evidence, not a state); else `warn` while a farm reads broken, or for
  `IBKR_NOTICES_DIAG_WINDOW_SEC` after a 316 or 10197; `ok` with the last notice named otherwise; its evidence
  is `{farms, recent}`.
- **IBKR's connectivity messages are kept too** (2026-10-14): 1100 / 1101 / 1102 go to the perf day file as
  `kind: "ib_notice"` rows with `notice: "connectivity_lost" | "restored_data_lost" | "restored_data_kept"`,
  `farm: null` (`farm_notices.record_connectivity`, called by `session_errors`).
- **Nova asks IB Gateway for its data back** (owner `ibkr/tape_recovery.py`; ADR 045 amendment 2026-10-14).
  When a line reads `dead`, Nova sends IBC's `RECONNECTDATA` (the Gateway's Reconnect Data, Ctrl-Alt-F: data
  farms only; the order connection stays) through IBC's command server (`gateway_api_heal.send_ibc_command`),
  at most once every `IBKR_RECONNECT_DATA_COOLDOWN_SEC` (300), only while `client.is_ready()` and never on a
  replay desk; `NOVA_TAPE_RECONNECT_DATA=0` turns it off. The attempt is `{ts, trigger, lines, silence_since,
  history_unanswered_since, command, sent: boolean | null, error, back: [symbol] | null, still_dead: [symbol] |
  null}` (memory, the last 20), logged, and written to the perf day file as `{schema_version: 1, kind:
  "tape_recovery", phase: "sent" | "verified", ts, asked_ts, ...attempt}`; `IBKR_RECONNECT_DATA_VERIFY_SEC`
  (30) after sending it records which of the lines printed since (`verified`). Its words join the dead line's
  reading ("Nova asked IB Gateway to reconnect its market data at 09:25:22 ET; 30 s later prints were back on
  GENK"). Whether it shortens a stall is measured, not claimed: inside the 2026-10-05 and 2026-10-14 events a
  new line request brought nothing back.
- **The evidence for IBKR** (`tools/ibkr_feed_report.py --date YYYY-MM-DD [--cache DIR] [--log FILE] [--out
  FILE] [--json]`, read only): the day's connectivity messages (the perf file, else the backend's
  `api-console.log`), each stall of `dead` lines (silences starting within 1 s are one) with every line's last
  and next AllLast print and the Level 1 updates IBKR delivered between them (`archive.db` `tape_ibkr`,
  `l1_ticks`; lines named only in `pipeline` are measured from the same start), chart-history silence, the
  IBKR messages near each stall, Nova's Reconnect Data attempts and the question for IBKR, in Markdown. Nova
  never sends it.

## Three lanes: who holds a Level 2 and a Time & Sales line (ADR 071, operator 2026-11-12 and 2026-11-13)

On 2026-11-12 the operator held 100 XLAB on Paper from the phone; the page went to the background for 16 s, Nova
cancelled XLAB's AllLast line ("no viewer left"), and IBKR's rule (one tick-by-tick request per instrument per
15 s) kept Time & Sales dark for 13 s after they came back. On 2026-11-13 auto-record held all 3 Level 2 lines on
stocks whose setups had ended (DGXX, SSII, MRLN): "I need the level 2 lane to always be for a human ... These auto
recordings are hurting me more than helping me".

- **Owner:** `backend/line_lanes/` -- `table.py` (pure: which stock each lane is on, and which lines a change ends
  and opens), `lanes.py` (the only code that opens or ends a live Level 2 or AllLast line), `yours.py` and
  `brain.py` (what moves your lane and the brain's; Claude's is moved by `agent_trader/lines.py`), `recording.py`
  (below), `view.py` (on the wire). Memory only: after a restart the first socket in front names your lane, the seat
  names Claude's, and the brain's program names its own again.
- **A lane is one Level 2 line and one AllLast line on one stock.** Three lanes, three owners: `you`, `claude`,
  `brain`. No owner takes, borrows or is lent another's lane, and an empty lane stays empty. A stock two lanes are on
  is one pair of lines; it ends only when the last lane leaves it.
- **Only a lane opens a live line.** `ibkr.depth.subscribe_async` and `ibkr.tape_stream.subscribe_async` open a live
  line only for a stock a lane is on; any other request is refused with `{ok: false, lane: true, error: <words>}`
  (no IBKR request is sent). A replay slot (a Sim desk off the live edge) is not a line and is unchanged.
- **Your lane** is on the last stock you opened in front: a `/ws/ibkr/depth/{symbol}` or `/ws/ibkr/tape/{symbol}`
  socket opened with `front=1` (the Trader tab in front, a pop-out's tab, the Desk's Trader slot, the phone's
  Trade screen) on a desk that is not replaying moves it there before the socket asks for its line. A socket with
  `front=0` never moves it. No timer ends it: closing the pane, hiding the tab, locking the phone or losing the
  link leave both lines up. It moves only when you open another stock in front, and then at once.
- **Claude's lane** is on the stock the seat names (ADR 068 decision 2) and empty otherwise, whether the seat is on
  or off. No one else uses it.
- **The brain's lane** (ADR 072 decision 10; owner `brain`, formerly `bots`) is on the one stock the brain names
  (`POST /api/brain/watch {symbol, why}`, `bot.md` "The brain's door") and empty until it names one, whether its
  switch is On or Off. No one else uses it; there is no rate limit and no minimum hold. The bots' setup picker
  (`bots.py`, `bots_pick.py`, `LANES_BOTS_TICK_SEC`) is gone.
- **The brain's Nasdaq book** (ADR 072 Amendment 5; `backend/ibkr/venue_book/`). While the brain's lane is on a
  stock and a Level 2 line is free, Nova also holds that stock's book on Nasdaq itself: `Stock(sym, "NASDAQ")`,
  `isSmartDepth=False`, `IBKR_VENUE_BOOK_ROWS` (20) rows a side, rebuilt from IBKR's row operations. It is a book
  of its own, kept apart from the lane's all-exchange Level 2: `ibkr.depth`, the Level 2 pane, Paper fills, the
  book watcher, a print's side, the view gate and the recordings never read it. A lane's own line comes first: with
  three different stocks on the lanes it waits (`error` says so), and it ends before a lane's line is asked for; a
  refusal by IBKR is asked again after `IBKR_VENUE_BOOK_RETRY_SEC` (15 s). On a replaying desk there is none: a
  book already open ends when the desk goes to a recorded session.
  - **Its request is let go by the Level 2 rule** ("Lines IBKR answers after Nova cancelled them" above): cancelled
    only once IBKR answered it (a row, 2152, a 317 reset); forgotten without a cancel when IBKR refused it; held
    while unanswered, the cancel going out when IBKR answers, and no other Nasdaq request is made meanwhile (the
    same stock wanted again takes the held request back). After a reconnect it follows the line's fate: kept by
    IBKR (1102) it lives on and is not asked twice; lost (1101) it is cancelled if answered, else forgotten; a
    dropped socket's request is forgotten. Nothing is sent while IBKR is not READY.
  - `brain.nasdaq_book` on `GET /api/ibkr/lanes`: `{venue: "NASDAQ", symbol: string | null, up: boolean, rows:
    boolean, seq: number, at: number | null, error: string | null}` (`symbol`: the brain's stock; `up`: asked on
    this IBKR session; `rows`: a book with a row has arrived; `error`: why it is not up, in words).
  - `WS /ws/ibkr/venue-book/{symbol}` only joins: it opens nothing, moves no lane and ends nothing. Frames:
    `{type: "subscribed", symbol, venue}`; `{type: "book", symbol, venue, data: {bids: Row[], asks: Row[]}, seq, at,
    sent}` for every changed book, a viewer that falls behind getting the newest; `{type: "waiting", symbol, venue,
    message}` each `MARKET_VIEW_BEAT_SEC` while the book is not up; `{type: "closed", symbol, venue, reason}` when
    the line ends (the socket stays open). `Row = {price, size, side: "bid" | "ask", mm}`, best price first, as
    IBKR holds the rows: `mm` is `NSDQ` or empty for the book's own orders, else the market maker quoting there, so
    a price level is its rows summed.
- **A line ends only when no lane is on its stock**, at once: no linger, no grace. Every socket still on it gets one
  frame and is closed: depth `{type: "error", symbol, message, evicted: true, lane: Lanes}`, tape
  `{type: "lane", symbol, message, lane: Lanes}`. A socket opened with `front=0` on a stock no lane is on gets the
  same frame at once. `message` names where your Level 2 is ("Your Level 2 is on XLAB -- open TGHL to bring it
  here"). The socket's pane does not ask again by itself (decision 4); opening the stock in front does. On the desk
  (ADR 071 amendment 8, `frontend/src/ibkr/laneWait.ts`) the pane shows its own words from `lane.you`, asks with
  `front=1` when it comes to the front or its words are clicked, and with `front=0` when its window's one
  `GET /api/ibkr/lanes` poll (every 5 s while a pane waits) finds a lane on its stock -- never by its backoff, and
  never by itself from the front. A pane brought to the front while its `front=0` socket had given no line yet asks
  once with `front=1` when that socket's lane frame arrives (#1333).
- **IBKR's 15 seconds:** a tape Nova cancelled may not be asked for again for `IBKR_TAPE_RESUBSCRIBE_GUARD_SEC` (16 s)
  after the cancel, unchanged until decision 10's measurement.
- **On the wire.** `GET /api/ibkr/lanes` and `/api/ibkr/status` `lanes`: `{schema_version: 2, you: Lane, claude:
  Lane, brain: Lane & {why: string | null, nasdaq_book: NasdaqBook | null}, tape_capacity}` (`nasdaq_book`: above) where `Lane = {symbol: string | null, since: number |
  null, depth: boolean, tape: boolean, recording: boolean, error: string | null}` (`depth` / `tape`: the line is up;
  `recording`: Nova records it, `recording-and-replay.md`; `why`: the brain's own words for naming the stock).
  Version 1 carried the lane as `bots` with the setup picker's fields. `GET /api/ibkr/capacity` names a line's
  holders `you`, `claude` and `brain`. `tape_capacity` is the shared tape admission below (formerly
  `auto_record.tape_capacity`).
- **Replaced:** auto-record's lines, line lending (`line_lending/`, `GET /api/ibkr/depth/lines`,
  `PATCH /api/ibkr/depth/lending`), Claude's take-back and its borrowing of an auto-record or a tab line
  (`agent_trader/room.py`, `tab_line.py`, `POST /api/agent/trader/take-back`), a resting Paper order's tape line
  (`practice/tape_hold.py`, `execution.md`), idle eviction at the cap (`evict_for_capacity`), the 16 s tape linger
  and the 0.75 s depth grace.

## The trading session ends at 20:00 ET (operator report, 2026-10-01 23:33)

"How come these things are getting triggered right now? ... the entire market is closed, no?" -- the Bots
page showed OM's first pullback and flat top forming ("new high 4.20 on a 12% leg"), NAMM's bull-flag pole and
RIBBU / XRPNU "pushing HOD". After the 20:00 close IBKR keeps the same SMART Level 1 lines moving with its
overnight session (20:00-03:50 ET, its OVERNIGHT venue; IBKR dates those trades to the next trading day): the
last moves while IBKR's own day volume and day high stand still (XRPN printed 27.49 over a 23.99 day high).
Nova made each of those prints a one-minute candle and a HOD Momo trade (78 HOD Momo alerts after 20:00), and
the setup scanner's day ran to midnight with no close: OM's leg was one 200-share print at 20:48, RIBBU's a
15:52 move nothing had ended, and after midnight the same prints began the next day (red to green read a 23:59
print as "the 09:30 open" and armed SDEV at 00:12).

- **One rule** (`market.trading_session_bounds` / `in_trading_session`, pure): Nova's trading session is
  04:00-20:00 ET on an exchange day (a weekday that is not an NYSE holiday; half-days are not modelled).
- **Candles.** `ibkr/l1_minute` makes a minute only from a last inside the session; outside it a last opens no
  bucket, reaches no listener and drops the volume baseline, so the next session's first print is a baseline.
  The `ibkr_l1` minutes already stored between 20:00 and 04:00 stay in `bars_intraday`.
- **HOD Momo, its L1 tick archive and volume boost** take only trades inside the session (`ibkr/l1_apply`,
  beside #541's prior-close rule). The rows' price patch still carries the line's last.
- **The setup scanner's day is the session** (`setup_scanner/engine.py`). A minute or price outside it is not
  read; the seed reads 04:00-19:59 (`hooks.default_seed`: the newest 960 rows had let overnight minutes push a
  busy morning out). From 20:00 every lane ends its day on each tick: a setup still forming goes back to
  `watching` and an armed or near one is disarmed, its open proposal withdrawn, with the reason
  `SETUPS_SESSION_CLOSED_REASON` ("the session closed at 20:00 -- the scanners start again at 04:00"),
  journalled, so the playback and the past setups end it there too. A restart after the close replays the day
  and ends it the same way.

## Chart bars say when IBKR history stopped answering (ADR 012, #555)

`GET /api/ticker/{symbol}/bars` on the IBKR store-first path (not a Sim replay, not Alpaca) and every `bars_patch` frame on `/ws/ticker/{symbol}` carry, in `coverage` beside `filling`, `last_error: string | null` and `last_error_ts: number | null` (epoch seconds): the backend's reason and time for the last historical fetch of that (symbol, timeframe) that IBKR did not answer -- a timeout (504) or an error answer / failed qualify (502), never a Gateway-down 503 or a 400 / 404. Both are `null` when there is none; a success clears the pair at once, and a failure nobody has asked about again is forgotten after `IBKR_HISTORICAL_FAILURE_MEMORY_SEC` (owner `ibkr/historical_failures.py`, in memory only, never stored in `bars_coverage`). A failed pair is not sent to IBKR again, for any priority, for `IBKR_HISTORICAL_FAILURE_BACKOFF_SEC`: the request is shed and the pane's own retry asks again, so a farm outage stops spending the 10-minute budget. IBKR refusing a request for pacing is an error answer too (502): ib_async hands the caller an empty list, and Nova keeps it from reading as "no bars" (`ibkr/bars.py`). A pane with no bars that is filling with `last_error` set reads "IBKR history did not answer — retrying" with the reason, not "Loading IBKR historical…"; a painted pane's header hint says the same.

**A pane still waiting on its history (operator report 2026-11-04).** "after a whole minute ... the 10-second chart isn't moving". RIOX's 10-second pane held 11-03's tape-built bars at $9.13 and today's first few at $13.70, with no IBKR fill on record. `/bars` took any stored bar for a painted pane and asked as `warm`, which is shed while `IBKR_HISTORY_WARM_RESERVE` (30) or fewer of the 60 are left: it was shed at 08:31:19 with 30 left. The pane has no poll and its retry ran only while it had no bars, so nothing asked again; 15 minutes later it still had no history, and the two days' prices stretched its axis until today's candles lay flat.

- `coverage` (IBKR store-first path) adds `history_pending: boolean` (owner `bars_store.history_pending`): true while the pane has no IBKR history it can show -- nothing stored, never filled (no `bars_coverage` row: the rows are the tape's or Level 1's own), or, intraday, last filled before this session's 04:00 ET (`market.session_key_for_ts`: 00:00-03:59, weekends and holidays belong to the last session). A daily pane's earlier sessions are its content. No bar count enters it: tape-built 10-second bars pass 100 in a busy quarter hour.
- An interactive read while `history_pending` asks as `open_chart`, an empty pane's priority; a painted pane's refresh stays `warm`, so the only new `open_chart` asks are each pane's first fill of the session. An `open_chart` fill waiting out pacing has one wake per (symbol, timeframe) (`historical_service._reschedule_after_wait`).
- The pane's capped retry (`chart/chartBarsStuckRetry.ts`) runs while it is `filling` with no bars or `history_pending`; a `bars_patch` or `/bars` answer without it stops the retry. An empty answer that leaves the client's tape candle in place (ADR 012, 2026-09-11) still writes its coverage to the entry (`chart/barsStore.ts`), so a pane whose first tape print beat its answer learns its history is pending too.
- `/bars?timeframe=10Sec` reads today's session only (`IBKR_BARS_SESSION_ONLY_TIMEFRAMES`): the stored rows from the session's 04:00 ET. Earlier sessions' 10-second rows stay in the store; every other timeframe reads as before.
- A painted pane's header hint names the day of an `as_of` that is not today's in ET (`formatCoverageStampEt`): "as of Nov 3 11:20 ET, filling…".

**A daily bar stored mid-session is not the finished day (#839).** `archive.db` `bars_intraday` adds
`written_ts REAL` (owner `bars_store.py`; added in place by `archive.db.migrate_bars_intraday_written_ts`,
existing rows keep `NULL`): the time a historical fill last wrote the row, set by every hist upsert and
never by an L1 overlay. It is per row because `bars_coverage.fetched_ts` is the series' last fetch and a
short payload advances it while older rows stay as they were. `bars_store.read(..., provenance=True)` adds
`w` (that time, or `null`) to each bar; the chart's `/bars` wire is unchanged. `bars_store.daily_bar_state`
reads a `1Day` row as `final` (written at or after 20:00 ET of its UTC date), `forming` (its session not
over), `partial` (written before its session ended, which has) or `unknown` (no write time); only `final`
is a finished session (`stock-read.md` for the stock read and the level map). The Large Cap metrics
(ADR 014; owner `large_cap_metrics.py`) read the last 21 completed sessions -- today's forming bar is left
out -- and answer every field `null` while one of them is not `final`, asking the paced repair
(`historical_service.schedule_daily_repair`, at most once per symbol per
`IBKR_BARS_DAILY_REPAIR_RETRY_SEC`); the roster check counts such a symbol as short of daily bars. Their
TTL cache, like the stock read's history cache, is read again when a fill writes that symbol's `1Day`
rows (`bars_store.daily_revision`, in memory); an empty or failed answer writes no row, so it finalizes
nothing and invalidates nothing.

**A crashed pane says why** (operator report, 2026-09-25: "Chart unavailable. The scanner is still running."). A chart pane that crashes (`components/TickerChartErrorBoundary.tsx`) shows the error's own words under that line and reports its timeframe (`source: "ticker-chart:1Min"`). It draws itself again once, after `CHART_CRASH_AUTO_RETRY_MS`; a second crash within `CHART_CRASH_AUTO_RETRY_WINDOW_MS` stays down. Its Retry button now takes the click. It had inherited the overlay's `pointer-events: none`, which passes clicks through to the chart, so it could never be pressed.

## The forming candle's volume (operator report, 2026-09-24)

"i do not see a volume coming up": a chart pane draws its forming candle from
`/ws/ticker/{symbol}` `trade_update` frames, which carry a price and the day's
running volume (`volume`: IBKR's RTVolume total, else tick 8) but no bar. The
bar store refreshes from IBKR history at most every
`IBKR_BARS_STORE_FRESH_INTRADAY_SEC` (the pane asks every `CHART_REFETCH_SEC`),
so the forming bar's volume used to appear only after the bar closed. Minute
and hour panes now count it on the desk (`chart/liveTradeApply.ts`): a bar's
volume is what the day volume grew by between its first update and its last.
The first day volume a pane sees is a baseline, so the bar it joined mid-way
has no live count -- the store's figure, or nothing, never a partial one. A
lower total the same day counts nothing (another counter on the line, below); a
later day's lower total restarts the baseline and leaves that bar unknown. Updates
arrive on price changes, so shares traded at an unchanged price just before a
bar closes count in the next bar; the store's bar replaces a closed bar's figure
when it lands, and a forming bar shows the larger of the two counts. 10Sec
volume stays the tape's own prints and daily volume the store's. No wire field
changed. A store refresh no longer rebuilds the forming candle from the last
trade (which flattened its open, high and low to one price every 30 s): the
live tip is put back on top, merged with the store's bar for the same minute.

**The store's live minute keeps every share** (operator report, 2026-11-04:
"a bunch of volumes that are pointed towards a zero" on CRIS). `ibkr/l1_minute`
puts an L1 update in the minute of IBKR's last-trade second, which trails the
update's arrival (CRIS that morning: 0.76 s at the median, 13 s at most), while
a quiet minute is written by the desk's clock once it ends. An update that
arrived after that used to open a fresh bucket holding only itself, and its
write replaced the minute's volume: 174 of CRIS's 271 live minutes held only
their last one or two updates' shares (04:00 stored 641 while IBKR's day volume
grew 130,136), 42.5M of the 82.9M shares IBKR counted. Against Massive's
consolidated tape the stored live minutes held 58% of XLAB's volume
(2026-10-16) and 55% of WETO's (2026-10-15), the median minute 3-5%, while the
L1 line's own day-volume growth matched it (103%, median minute 1.000).

- The symbol's newest minute stays in memory after it is written. An update
  stamped in it joins it and the whole minute is written again; listeners
  (the setup scanner) hear a minute once, when it is first written.
- An update stamped before the newest minute never reopens a closed candle;
  its shares count in the newest one. A written minute from an earlier day is
  let go at ET midnight: IBKR repeats a line's last trade on the new day's
  first update, and a minute held overnight would take that trade's shares
  again.
- `bars_store` never lowers a stored live minute's volume (`MAX`), so a smaller
  count -- a restarted process that joined the minute late -- cannot replace a
  larger one. A hist row is never touched, as before.
- IBKR's own historical minutes, which replace these, measured 93% of the
  consolidated tape on XLAB and 90% on WETO (94.5% of the L1 count on CRIS):
  a minute's volume drops a few percent when its hist bar lands.
- **Only growth above the session's highest day volume counts**
  (`l1_minute.volume_increment`; the desk's forming bar the same,
  `chart/liveTradeApply.stepLiveVolume`). The line carries a second counter or a
  stale total now and then: XLAB 2026-10-16 19:59:58 read 171,624,612 (the
  tape's own total), 166,339,148, 171,624,612. A lower total taken as a new
  baseline counted each return to the real one again. 2,949 of 19,984 streamed
  symbol-days gained shares no one traded, FRGT 2026-10-06 186M on a 220M day.
  Counted this way, the line matched the consolidated tape on all 13 stock-days
  checked (99.8-100.7%), where master's rule read up to 4.6x. A total above
  `IBKR_L1_DAY_VOLUME_MAX` (50 billion; 10^6-scaled totals on 2026-09-18 / 09-21)
  is no volume figure. A new session starts its own count, with or without a
  last between the sessions.
- **Minutes stored before these fixes** keep their wrong volume until a hist bar
  replaces them. `tools/repair_live_minutes.py` (rule: `archive/live_minute_repair.py`)
  is a dry run by default, reading `archive.db` read-only.
  - It counts each minute from `l1_ticks`' streaming rows (IBKR's whole second;
    the table reprice's rows, on the desk's clock, are left out) by master's rule
    and by `volume_increment`.
  - `--apply` moves a row only on a fingerprint: `fragment`, whose volume is its
    last few updates' shares by master's rule; or `phantom`, which is master's
    whole count where the builder's now differs. The row takes the builder's count.
    Master also counted the lastSize of each update it took as a baseline, which
    the archive does not keep, so a match may sit up to 10,000 shares a drop above.
  - It never touches a hist row or a minute from the last 15 minutes. A minute
    whose first update follows 60 s of silence (a restart, or a line back from
    out of the line budget) only comes down: its count holds the shares traded
    while the line was away. It writes a row only if it still holds the volume
    the plan read.
  - Scored against Massive's consolidated tape, the repaired live minutes of six
    stock-days held 96-106% of their volume (13-134% as stored), median minute
    1.000.
  - `--json` report: `{schema_version: 1, days: [{day, whole, fragment, phantom,
    other, gap, no_ticks, recent, shares_added, shares_removed}], totals: {the
    same keys}, top: [{symbol, day, shares_moved}], applied: rows written | null}`.

## Earnings and splits on the daily charts (operator ask, 2026-10-12)

"i want the earnings to show on the daily charts and same thing for reverse splits or splits", then "make
sure its accurate please!". The daily, weekly and monthly panes draw an **E** ring on the day a company's
results came out and an **M** ring on the day a split took effect (Webull's letters), in a row along the
bottom of the price pane that the candles keep clear of; the pointer on one opens its card. Owner
`backend/chart_events/`; desk `frontend/src/chart/ChartEventMarkers.tsx`. Display only: nothing places, sizes
or gates on an event.

`GET /api/chart-events/{symbol}` answers from memory at once and reads in the background (`reader.py`), the
symbol asked last first:

```json
{
  "symbol": "MNDR", "status": "read | reading | error | off", "stale": false, "fetched_at": 1791850000.0,
  "error": null, "retry_at": null, "replay": false, "through": null,
  "earnings": {
    "status": "read | no_cik | error", "source": "sec", "cik": 1976695, "name": "Mobile-health Network Solutions",
    "error": null, "releases_known_since": "2024-09-12", "foreign_6k": true,
    "scan": {"since": "2024-09-12", "listed": 38, "pending": 0, "failed": 0},
    "events": [{
      "id": "earnings:0001493152-26-009765", "kind": "earnings", "day": "2026-03-12",
      "release": {"form": "6-K", "accession": "0001493152-26-009765", "day": "2026-03-12", "filed": "2026-03-12"},
      "other_releases": [], "report": null, "report_pending": true,
      "said": "Mobile-health Network Solutions Announces Unaudited Interim 2026 Financial Results ...",
      "fiscal_year": null, "fiscal_period": null, "period_label": "2026 H1",
      "period_start": null, "period_end": "2025-12-31", "period_months": 6,
      "revenue": {"value": 3948768.0, "unit": "USD", "form": "F-1/A", "filed": "2026-04-17", "period_end": "2025-12-31"},
      "net_income": null,
      "eps": {"value": -0.51, "unit": "USD/shares", "form": "F-1/A", "filed": "2026-04-17", "period_end": "2025-12-31"},
      "source": "sec"
    }]
  },
  "splits": {
    "status": "read | error", "error": null,
    "lists": {"massive": {"status": "read | absent | error", "path": "..."}, "sec_confirmed": {"status": "..."},
              "yahoo": {"status": "read | error"}},
    "events": [{"id": "split:2026-06-29", "kind": "split", "day": "2026-06-29", "ratio": 0.1666667,
                "new_shares": 1, "old_shares": 6, "reverse": true, "sources": ["massive", "yahoo"],
                "disagreement": null}]
  }
}
```

**Earnings come from SEC EDGAR** (`earnings.py`, `release_text.py`): the submissions file and its older pages
back ten years, the registrant's financial facts (companyfacts), and the words of each 6-K and Item 2.02 8-K
of the last 760 days (one request each; its Exhibit 99.1 too when the cover only says a press release is
attached). A *report* is a 10-Q, 10-K, 20-F, 40-F or a 6-K that carries financial facts; an amendment is none,
and two reports of one period are one. A *release* is an Item 2.02 8-K whose words do not show it to be
deliveries, a restatement (Item 4.02) or an offering, or a 6-K whose words report results -- never delivery
results, a profit alert or a date to come. It is *strong* when its words say results, *weak* when it is an 8-K
that was not read or only attaches a press release, *preliminary* when it says preliminary results. An event is
one report, marked on the day its results came out: from its period's end to five days after it, the strongest
kind of release there is -- of those by the report's filing the last one, or the first of a cluster within
three days of it (a press release and the Hong Kong results a day later); else the first after the report --
else the report's own day. The last, since what comes earlier in a quarter is not the results: TSLA's
deliveries on the 2nd, a preliminary, an acquisition with "certain financial results". A strong release that
no report has followed yet is an event of its own (`report_pending`). A release's
day is the one it gives (the company's "On August 12, 2025", an 8-K's date of event) when that is within six
days before its filing, else its filing day. Figures are the report's own tagged facts for its current
period (the quarter for a 10-Q, the year for an annual report): total revenue (`Revenues`) before revenue
from contracts, net income, basic EPS, USD first; for a release with no report, the first filing that
tagged that period, which the card names ("as tagged in the F-1/A of Apr 17, 2026"). A figure nobody tagged
is null. `period_label` is SEC's fiscal year and period, or for a 6-K the company's named quarter or its
period against `fiscalYearEnd` (MNDR: six months to Dec 31, 2025 with a June year end is "2026 H1", as Webull
shows it). For a registrant that files 6-Ks, a report from before its 6-Ks were read (`releases_known_since`)
is left out rather than marked weeks late on its filing day. Whether results came before the open or after
the close is not said: the submissions file's `acceptanceDateTime` is true UTC for some filers and the
Eastern time shifted twice for others.

**Splits merge three lists** (`splits.py`): the Massive reference archive's `splits.json` (2016 on, under
`NOVA_MARKET_DATA_DIR`), the SEC-confirmed splits beside the leaderboard store (`splits_confirmed.json`,
`schema_version` 1), and Yahoo's split history. Lists that give one split within three days and 1% of ratio
are one event on Massive's day, naming every list; a day or ratio a list disagrees on is said in
`disagreement`, never dropped. On 150 tickers with Massive splits since 2024, Yahoo listed 114 of 159 on the
same day with the same ratio, none on another day, and missed 43 -- OTC names, funds and stock dividends
mostly, but also LAZR 1-for-15 and SING 1-for-100 -- so Yahoo alone is not enough. A list that cannot be read
is named in `lists`, never read as "no splits".

**On a Sim replay** (`replay: true`, `through` the playhead) each part's events are cut to what was known
before the replayed day, plus a split that takes effect on it (`routes.known_by`); live answers carry every
event. The pane draws a mark only on a candle that holds its day, so nothing past the newest candle shows.

**Freshness and failure.** A read is kept in memory for its session day (until 04:00 ET); a part that fails
keeps its reason (and the last good events) and is read again after 30 s, 2 min, then every 10 min. SEC
requests carry the desk's `SEC_USER_AGENT`, one second apart (the catalyst feed, the dilution read and this
read stay under SEC's 10 a second); Yahoo gives up after 15 s. Nothing is persisted. `NOVA_CHART_EVENTS=0`
turns it off, and the pane says so.

**On the desk.** The pane asks when it shows a daily+ timeframe, again every 3 s while `status` is `reading`
or `scan.pending` is above 0, every 10 minutes after, and at once when its newest candle changes. A mark sits
on the first candle on or after its day (within a week) on a daily pane, on the candle whose week or month
holds it otherwise; two on one candle stack. The card shows Date, Period, Revenue, Net income, EPS, the
release and report filings, the 6-K's own sentence and the sources; a split's card its ratio in shares
("1 for 6") and the lists that have it. A source that could not be read is a chip on the pane, not an empty
row. The demo answers SMPL with Nova Marketing Sample Data (`demo/data/events.ts`).
