# Data schema: Scanner rows, floats, the leaderboard and watchlist rows

Part of `AGENTS.md` §3 (Data Schema), which indexes every file in this folder. Owners: backend/scanner_surface.py, backend/leaderboard/, backend/strategy/. Same law as the constitution: a wire or persisted shape changes here first, in the same commit as the code (Invariants #1 and #5).

## Scanner rows and HOD Momo alerts on the wire (QA batch, 2026-09-22)

The REST scanner routes and `/ws/scanner` (`roster_replace` and the connect
snapshot) serve rows through one pipeline, `scanner_surface.surface_rows`:
blocklisted symbols removed, listing `exchange` attached, reference columns
decorated, Large Cap scored -- a roster push can no longer bring back a
blocklisted ticker or drop `large_cap_score`. Each row may carry
`rvol_source: "yfinance" | "alpaca" | null`, naming the average daily volume
`rel_volume` divides by (null or absent when unreported; the desk then says
so rather than guessing). A price-patch row's existing
`quote_quality: "close_fallback"` means the price is IBKR's prior close with no
trade yet; the desk shows it as such and states no change.
`GET /api/scan/envelope` (owner `routes/scan.py`) answers `rev`, `mode`,
`health` (with `integrations`), `data_feed`, `feed_error: string | null` and
`tables: {gappers | gainers | losers | afterhours | large_cap: {table_state,
roster_ts, last_scan}}` -- never rows. A persistent-authoritative desk (ADR
008), whose rows follow `/ws/scanner`, polls it so mode, health and feed
errors do not freeze at mount. On a weekend or NYSE holiday `mode` is
`closed` all day, every day-trade table reads `frozen` with the last exchange
day's rows, and a table's `session_key` is that day's date (ADR 008 amendment,
operator report 2026-10-17); Large Cap stays `live` (ADR 014).
At the 04:00 ET rollover every day-trade table the new session clears goes
out as a `roster_replace` with `rows: []` and the new `session_key`
(`scanner_push.schedule_roster_replace`), and a desk whose table `session_key`
moved replaces its rows outright: the empty-update "last-good" hold covers a
blip inside one session only. Before this a desk left open over Monday 04:00
kept Friday's After Hours and Losers rows all premarket (operator report,
2026-10-19).
The HOD Momo feed rolls the same way (#800): when its 04:00 ET session key
moves, the backend archives the ending session's alerts under that day,
clears the session's collections and restates `{"type": "initial", "alerts":
[], "total": 0}` on `/ws/hod-momo` to every open desk, with no reconnect,
since an `alert` frame only adds to a desk's list. It is the frame a desk
gets on connect and after `DELETE /api/hod-momo/alerts`, and one path sends
all three (`hod_momo_alerts.restate_feed`, `add_desk`): the list changes, and
every frame about it goes out, under the feed's lock (`HodMomoState.feed_lock`,
also held while the flush loop adds and sends due alerts). So each desk gets
an alert raised before the restatement ahead of it and one raised after it
behind it, and no alert of the ending session follows the restated list. A
desk whose send fails is dropped and never stops the others; a check that
finds the same session sends nothing; a cold start is no rollover and keeps
the session's saved alerts. A frame goes to every desk at once, and each desk
has `HOD_MOMO_DESK_SEND_TIMEOUT_SEC` (2 s) to take it (#1264): a desk that
stopped reading without closing its socket (a frozen window) is dropped, logged
at warning, and its socket closed by the backend with code 1013
(`HOD_MOMO_DESK_HUNG_CLOSE_CODE`), never left connected and deaf. The desk
reconnects on that close as on any other and gets the whole list in its
`initial` frame. The other desks have the frame at once; the feed's lock, and
so the next alert, the rollover, Clear and a new desk's connect, waits at most
that limit, once, for the hung desk. The same limit covers a new desk's first
`initial` frame. The desk (`useHodMomoStream`) reads any `initial`
frame as the whole list: rows and count are replaced together, alerts still
waiting in its batch are dropped, and a snapshot never pings or raises a
watch-list toast -- only an `alert` frame it has not seen does. The Scanner's
HOD Momo / Running Up lists and counts and the Trader's Focus rail read that
one list (a pop-out window holds its own socket and gets the same frame). A
Sim desk off the live edge keeps the alert history at its playhead
(`HodMomoProvider`); the live list underneath is replaced all the same, so the
live edge shows the new session.

No socket frame on `/ws/scanner` or `/ws/hod-momo` carries a bare `NaN` /
`Infinity`: a non-finite float is `null` (`scanner_wire.dumps_wire`,
`hod_momo_models.alert_to_dict`). A HOD Momo alert's `id` is
`"<created_ms>-<SYMBOL>-<strategy_id>"`, taken from when Nova raised it
(`created_ts`), so two alerts raised on one stale print never share an id;
`timestamp` stays the trigger print's time. `change_pct` is `number | null`
-- null when the snapshot had none, never an invented 0.0. The HOD debug
snapshots' `last_enriched` is epoch seconds (`time.time()`), `0` when never
enriched. Integration-health `detail` strings are ASCII.

QA pass two (2026-09-22, Scanner / header / layout batch): a cached scanner
row -- and so every REST reply -- carries `quote_quality: "close_fallback" |
null` once an L1 tick has touched it (`ibkr/l1_apply.py`): `close_fallback`
means the price is IBKR's prior close with no print yet, `null` states a
print; a row no tick has touched has no key. A name-only row's `volume` is
`null` until a quote carries one (never a placeholder `0`), and an L1 tick
without a volume leaves the row's volume as it was. The universe gapper
enrichment and the after-hours L1 reprice stamp `rvol_source: "alpaca"` on
the RVOL they divide by the Alpaca IEX average. A gapper / after-hours row
restored from a snapshot has `change_pct` / `change_abs` measured from its
price against the prior close (`null` when either is unknown) -- never its
gap. A HOD alert restored from disk (today's restore and
`/api/hod-momo/history/{date}`) created before `HOD_MOMO_INVENTED_CHANGE_BEFORE_TS`
with `change_pct` exactly `0` reads `change_pct: null` (the pre-fix fill-in);
the archive file is not rewritten. `/api/hod-momo/debug/symbol/{sym}` and
`DELETE /api/hod-momo/blocklist/{symbol}` accept a symbol with a slash
(`BRK/B`). `/api/strategy/*` grades the rows the Scanner shows
(`scanner_surface.surface_rows`: blocklist out, RVOL / float / news in), and a
move past +100% reaches the graders in percent so it is never read as a
fraction under 1.0. Bar-derived sensor readings (`vwap`, `macd`, `emas`,
`last-move`) add `data.bars_as_of` -- epoch seconds of the newest 1-minute bar
they were computed from, `null` without bars -- so the board can say a
reading is stale.

**The gap is never yesterday's** (operator report, 2026-09-24: GCTK read
+9.9% on the Focus rail all premarket while it traded +103% on its prior
close). IBKR's open tick (14) names the previous session's open until the
regular session opens, so it counts as today's open only from 09:30 ET on an
exchange day (`ibkr/open_tick.py`, for the streaming line and
`snapshot_quotes`). Before then a Gainers / Losers row's `open` and
`gap_percent` are `null` (unknown, never 0); a repriced row takes the quote's
open over one it stored. A Gappers row's `gap_percent` is its `change_pct` --
the move against the prior close -- in its roster rows and in every
`price_patch` tagged `gappers` (`gapper_view.patch_for_table`); the patch used
to carry the Gainers row's open-based gap, so the Gappers table, the Focus rail
and the Trader tab showed yesterday's open-to-close move, frozen, and flipped
to the real move on each roster replace.

**Live rows state their halt** (#487, operator decision 2026-09-24): every row
`surface_rows` serves carries `halted: boolean | null` -- is the symbol halted
now -- read when the row is served, from memory only
(`ibkr.halt_status.halted_now`: no network or database wait, safe on the IB
loop). IBKR decides where Nova holds a live L1 line (session ready) whose
incoming tick 49 has reported: `0` is `false`, `1` / `2` `true`, `-1` or no
report yet no answer -- the Level 2 header's precedence. Otherwise the Nasdaq
Trade Halt RSS decides while it is answering (its last read succeeded and is
younger than `NASDAQ_TRADE_HALT_RSS_FRESH_SEC`): an open row (no trade
resumption, or one still ahead) is `true`, no open row `false` -- except while
the read lists a market-wide circuit breaker, which carries no end time, so
nothing reads `false` then. Anything else is `null`: not known, never "not
halted", and a halt is never inferred from quiet tape. It is a view over the
row, stamped on the served copy and never written into the cache (ADR 008);
The scanner socket also sends `halt_patch` (#571): `{type: "halt_patch",
rows: [{symbol, halted: boolean | null}], ts}` when tick 49 changes, on an RSS
refresh (including removals or an unavailable feed), and when an RSS answer
ages out. It updates only the served halt overlay, including a frozen table;
cache rows, membership, prices, metadata and timestamps stay untouched. A
history desk ignores live halt patches. The Scanner's Halted chip filters live and
played-back boards alike -- it keeps `true` and `null` and drops `false` -- and
a row stated halted shows the HALTED mark.

**The NEWS window is the trading session's, not the calendar day's (2026-10-19).** `has_news` and
`newest_headline_at` (the scanner's Alpaca lookup, the IBKR-discovery badge cache and the ticker
news route) read the articles published since the previous exchange day's 16:00 ET close, relative to
the session on screen (`market.news_window_start`, built on `session_key_et`): Monday premarket reads
Friday evening and the weekend, the 16:00-20:00 releases stay after midnight, and Friday's boards keep
their news all weekend. Alpaca's `start` is that instant in RFC-3339 UTC, never a bare date (Alpaca
reads `2026-10-17` as 00:00 UTC, 20:00 ET the evening before). The badge cache starts over at the
04:00 ET session rollover, not at ET midnight. The prior close is 13:00 ET on an NYSE early close
(`NOVA_OS_NYSE_EARLY_CLOSES`). The scanner lookup follows Alpaca's `next_page_token` (at most
`NEWS_BADGE_MAX_PAGES` pages of 50) until every asked symbol has an article or the window is exhausted.
No wire field changes.

## When HOD Momo alerts, and why it did not (PFAI, operator report 2026-10-13)

PFAI ran $2.55 -> $8.81 from 08:15 to 08:23 ET and HOD Momo's first alert reached
the desk at about 08:20:48, at the top of its first leg. Five causes, each fixed:

- **Pace RVOL reads a measured volume curve.** `rvol` with `rvol_source:
  "ibkr_pace" | "yfinance_pace"` (HOD Momo), the after-hours rows' `rel_volume`
  and the large-cap metric are today's volume over the average daily volume times
  the share of a day's volume normally traded by now (`market.volume_day_elapsed_fraction`),
  read off `RVOL_VOLUME_CURVE_CUM_FRAC` (`constants_hod_momo.py`): measured from
  the Massive minute bars, 492 ordinary stock-days of 93 small caps, volume-weighted
  (8.1% by 08:00, 10.0% by 08:20, 13.9% by 09:30, 54.3% by 12:00, 94.9% by 16:00
  of the 04:00-20:00 day). It replaced a straight line over 04:00-16:00 (36% by
  08:20), which read a premarket mover's RVOL ~3.5x low: the master gate's
  `min_rvol` 1.5 held PFAI's 08:20:28 break of its $3.65 high until it had traded
  275k shares (08:20:37). The 5-minute RVOL's typical bar reads the same curve.
- **A burst's first alert is not held.** The first trigger of a symbol's burst
  is due at once and reaches `/ws/hod-momo` within `HOD_MOMO_FLUSH_TICK_SEC`
  (0.25 s); the triggers inside the next `master.consolidation_sec` (10 s) fold
  into one row per strategy at the burst's end, its `consolidation_count` the
  repeats only (`hod_momo_alert_queue`). The desk adds the two rows of a symbol
  (`collapseAlertsBySymbol`), so the counts it shows are unchanged; the first
  used to wait the whole 10 s.
- **One late name never mutes the rest.** An `age_gate` check in the HOD
  integrity report (`GET /api/hod-momo/debug/integrity`, `/api/integrity`) that
  fails carries `breadth: "one_symbol" | "feed"`: `one_symbol` when only the max
  age is over its line, `feed` when the p95 is. The banner still fails either way;
  alerts are suppressed (`integrity_fail_suppress`) only for a failing HOD check
  without `breadth: "one_symbol"` -- dead ticks, a starved active set, a late
  feed (`integrity_live.hod_alerts_suppressed`). One name's quote 0.23 s past
  3 s had muted every alert for 20-50% of the premarket and ~90% of 09:30-09:40.
- **Change and gap.** HOD Momo's `change_pct` is measured from the IBKR quote's
  previous close, else from the Gappers / Gainers / After Hours row's
  `prev_close` (`hod_momo_day_moves.day_moves`); `gap_pct` from today's open
  (`ibkr.open_tick.todays_open`, so null before 09:30) -- both null when no close
  is known. At the 04:00 ET roll each snapshot forgets `change_pct`, `gap_pct`,
  `volume`, `rvol` and `rvol_5min` (`hod_momo_session.clear_day_fields`): a
  carried value alerted DCX at "+58.6%" while it fell.
- **Why it did not alert is kept.** `GET /api/hod-momo/debug/why/{symbol}?date=YYYY-MM-DD&start=&end=`
  answers `{symbol, day, changes: [...]}` from the decision journal,
  `<log dir>/hod-decisions-YYYY-MM-DD.jsonl` (the 04:00 ET session day, kept
  `HOD_MOMO_DECISION_JOURNAL_KEEP_DAYS` = 10; owner `hod_momo_decision_journal`).
  A line is written when a symbol's verdict changes kind, never per tick:
  `{schema_version: 1, ts, day, symbol, price, volume, rvol, change_pct,
  float_shares, session_high, gate: string | null, fired: [strategy_id],
  blocked: {strategy_id: reason}}` (a disabled strategy is left out). A replay
  writes none. The per-trade `hod_momo.log` rotates every ~10 minutes at a busy
  open, so it could not say why PFAI waited.

Two line bugs found with it, no wire change: HOD's owner stays on a quote line
it shares with a table (`plan_stream_symbols` -> `hod_owned`), so a row leaving
its table no longer cancels and reopens the line (204 flaps on 52 names that
premarket); and a surge seed that found no stored bars is asked again every
`HOD_MOMO_SURGE_SEED_RETRY_SEC` for `HOD_MOMO_SURGE_SEED_RETRY_WINDOW_SEC`, so
the setup scanner's IBKR history seeds the buffer and the session high once it
lands (181 names stayed live-only all day).

## HOD Momo's background quote pass: one deadline, and how it went (#891)

Every `HOD_MOMO_ENRICH_INTERVAL_SEC` (30 s) the enrichment loop backfills volume,
change and RVOL for the HOD Momo active set (owner `ibkr/background_quotes.py`):
a name with a live Level 1 line is read from it; of the rest at most
`HOD_MOMO_ENRICH_SNAPSHOT_MAX` (10), the longest since their last try first, go to
`ibkr.discovery.snapshot_quotes(budget_sec=HOD_MOMO_ENRICH_SNAPSHOT_BUDGET_SEC)`
(18 s, inside the 25 s thread bridge). Live prices never come from this pass.

- **One deadline.** `budget_sec` (at least 0.5 s) is one deadline for the whole
  call: the contract qualify, the wait for the shared cold slot
  (`ib_scheduler.cold_slot(deadline=...)`, which ends that wait with
  `ColdDeadlinePassed` instead of its own 20 s) and each chunk's wait take at most
  what is left of it; the clock is read again once the slot is held; no request is
  sent at or after it. Whatever answered by then is returned, whether the call
  stopped on the budget, a busy slot, a slot the scheduler called stranded, or an
  open chart's history request (`ColdDropped`). Before, a chunk queued behind
  another cold request, or started inside the last half second, was still sent
  after the budget, and a slow chunk plus a queued one could reach the bridge's
  ceiling and lose every answer. A caller that passes no budget is unchanged: each
  chunk waits `timeout_sec`, the slot wait is the scheduler's, and a timeout
  answers `{}` (or raises with `require_success`).
- **`report`** (optional out-parameter of `snapshot_quotes`): `{asked, answered,
  stopped, detail}`; `stopped` is `null` when every chunk was asked, else
  `budget` | `queue` | `slot_stuck` | `preempted` | `timeout` | `error` |
  `not_connected` | `no_contracts`.
- **The pass record** (`background_quotes.status()`, process memory): `{passes,
  last: {at, outcome, stopped, detail, symbols, live, asked, answered, waiting,
  elapsed_sec} | null, last_ok_at, last_failure: {at, stopped, detail} | null,
  failing_since, failures_in_a_row, recovered_at, recovered_after}`; every time
  is epoch seconds or `null` when it has not happened since this backend started.
  `outcome` is `ok` (every name of this turn was asked), `partial` (stopped early
  with answers), `deferred` (gave way to a chart or a busy slot with none),
  `failed` (no answer inside the budget, IBKR not connected, an error, or
  `stopped: "bridge"`: the bridged call timed out, was refused, or its session
  reconnected under it, so its result was dropped) or `idle` (the universe is
  empty). Only `ok` and `partial` end a run of failures and set `recovered_at`.
- **`/api/diagnostics`** adds the `hod_enrichment` row (group `market_data`):
  `ok` for a whole, partial or deferred pass, with the counts, the reason and its
  age, and "recovered ... after N failed passes" for 30 minutes; `warn` for a
  failed pass, with the reason, how many in a row, when the last good pass was
  ("unknown" when there was none) and `since` the first of the run; `off` when
  there is nothing to enrich or IBKR is not connected; `unknown`, saying why,
  before the first pass and when none has finished for three intervals plus the
  bridge wait. The row is a fact for the checklist: nothing reads it, or the
  record, to permit or refuse an order.

## Float credibility and short-interest dates (#532)

Every float and short-interest figure is Yahoo's (`fundamentals.py`). The
fundamentals payload (`fetch_fundamentals`; the ticker detail's `fundamentals`)
keeps `shares_outstanding` and adds `held_percent_insiders` (Yahoo's
`heldPercentInsiders`, a fraction: 0.128 = 12.8%), `short_interest_ts` (Yahoo's
`dateShortInterest`: epoch seconds of the FINRA settlement the short interest
is from), `float_contradicted: boolean | null`, `float_contradicted_reason:
string | null`, `short_above_float: boolean | null` and
`short_above_float_reason: string | null` -- each `null` when Yahoo gives none.
`short_ratio` is Yahoo's own ratio (short interest over Yahoo's average
volume), never FINRA's days to cover. A float is **contradicted**
(`fundamentals.float_credibility`, pure) when it is under
`FUNDAMENTALS_FLOAT_MIN_NON_INSIDER_SHARE` (0.5) of shares outstanding x (1 -
insiders): `true` when that fires, `false` when shares outstanding and insiders
are known and it does not, `null` otherwise; the reason names the counts. A
float above shares outstanding is never flagged -- the share count is the stale
field there and it cannot pass a low-float gate falsely. **Short interest above
the float is a warning, never a gate** (operator decision 2026-09-24: "make sure
it never blocks those setups, just gives an on-screen warning"):
`fundamentals.short_above_float` (pure) is `true` when short interest exceeds
the float, `false` when both are known and it does not, `null` otherwise. It
cannot tell a stale float from shares lent more than once, which is what a
heavily shorted name looks like, so no gate reads it: the desk shows the short
interest as "9.0M!" in amber with the reason first on its hover (scanner Short
Int., Fundamentals panel, Trader side column) and adds the reason to the float's
hover; `/api/why` facts carry `short_above_float` and the short-interest
check's `detail` adds the reason (its state is unchanged), as does the stock
read's short-interest row. Until 2026-09-24 (#532 follow-up) the same condition
also set `float_contradicted`, so a squeeze with more than 10M shares
outstanding could be refused a Low Float gate. Every scanner row
(`scanner_surface.surface_rows` -> `mover_enrich_view.decorate_rows`) adds
`shares_outstanding`, `short_interest_ts` (only while the row's
`short_interest` is the cached figure, else `null`: a date is never pinned on
another report), `float_contradicted` / `float_contradicted_reason` (judged on
the row's own float and shares outstanding) and `short_above_float` /
`short_above_float_reason` (the row's own float and short interest).

**Max-float gates read it** (#532 point 2, operator decision 2026-09-24: ship
it now). The fact that holds is float <= shares outstanding, so a contradicted
float passes a max-float gate only when `shares_outstanding` is at or under the
gate's limit; when shares outstanding is over the limit or unknown the float is
**unknown, and never a pass** -- not even where an unknown float passes. One
pure rule, `strategy/float_gate.float_for_gate(float, limit, contradicted,
shares_outstanding) -> (passes, reason)`, for every gate; a float whose check is
`false` or `null` (unchecked) is judged exactly as before. HOD Momo's
`max_float` (the "Low Float" strategies) refuses it `float:contradicted(shares_out=
<count>><limit> | unknown)` and queues no second Yahoo read; `TickerSnap` carries
`float_contradicted` / `shares_outstanding`, set with the float they describe
(the fundamentals enrichment loop and the after-hours runner; a float given
without its check -- a HOD replay's archived float -- is unchecked). The setup
grade's float pillar is `null` (unknown, never failed) and a template's stock
filter keeps the setup out even with `unknown_passes` (replayed eyes read the
check from the recorded leaderboard row). The Five Pillars float
pillar fails with the reason as its `detail`, and the Contenders float score is
0 (a rescued float scores on shares outstanding, the most it can be).
`LEADERS_RULES` refuses it `float_contradicted`. HOD Momo `min_float` and the
scanner's Float chip (a view filter that keeps what it cannot judge) still
compare the float as shown. On the 2026-09-23 audit at a 10M line: SECZ (8.45M
float, 163.27M out), RNAZ (2.15M, 16.93M), WNW (156K, 26.33M) and LGCL are
refused; WHLR (54K, 568K), HAO and HKIT pass.

The desk shows a contradicted float as "54.0K?" with the
reason on hover, and short interest with its settlement date ("566.0K (Aug
31)"; the scanner's second line "8/31 · 6.9") and Yahoo's ratio named on hover
and in the quote panel's "Short Ratio (Yahoo)".

**A filed share issuance is a warning, never a gate** (operator decision on #700, 2026-10-02: "warn, don't
block"). Yahoo's float and share count lag an issuance by weeks: after AMOD's 8-K of 2026-10-01 issued
51,621,560 shares for 3,170 bitcoin, Yahoo still read 4,966,818 outstanding and a 630,935 float. Owner
`catalysts/issuance.py` (in memory; re-read off the loop every `CATALYST_ISSUANCE_REFRESH_SEC` from the live
catalyst feed's store, one filtered query; a store not on disk leaves it empty): per symbol, the newest SEC 8-K
of the last `CATALYST_ISSUANCE_LOOKBACK_DAYS` (30) with Item 3.02, or with Item 2.01 that the catalyst rules
label a raise (`classify.shares_issued`). Every scanner row (`mover_enrich_view.decorate_rows`) and the ticker
detail's `fundamentals` (REST and the socket's `detail_update`) add `shares_issued: {published_ts, source, form,
items, title, url} | null` and `shares_issued_reason: string | null` ("Shares were issued per the SEC 8-K of Oct
1 11:30 ET (Items 2.01, 8.01): Yahoo's float and share count predate it. A warning only: no gate reads it"). The
desk reads the float as "630.9K?" with that reason first on hover (scanner Float, Fundamentals panel, Trader side
column), the stock read's Float row reads "630.9K?" (`warn`) and its rotation "81.9x today?", and `/api/why`'s
float checks read unknown (below). The figure is still Yahoo's: `float_contradicted`, the HOD Momo floats, the
setup grade, `LEADERS_RULES` and every max-float gate are unchanged, and nothing parses a share count out of a
filing (PIPE shares may not trade until a resale registration, so the tradable float is not known either way).

## Row shades on the Scanner lists (operator approved 2026-10-26)

Presentation only: no wire shape changes. One rule (`frontend/src/scanner/rowShades.ts`, thresholds in
`constantGroups/scanner_board.ts` `SCANNER_SHADE_*`) shades every list `ScannerTableRow` draws -- Gappers, Gainers,
Losers, After Hours, live or played back -- and leaves the Large Cap swing table plain:

- **Float cell** (`data-float-shade`): under 10M `low` (the brightest), 10M-20M `mid`, above none.
- **Volume cell** (`data-volume-shade` 1-5): deepens with `volume` up to 1M shares, then stays at 5.
- **Whole row** (`scanner-row--hot`): a `low` float and a day relative volume of 5x or more. "Day relative
  volume" is the Rel vol chip's own reading (`boardFilters.dayRelVolume`): a Sim row's time-of-day RVOL is another
  basis and never counts.

An unknown figure is never shaded. A float the row itself doubts (`float_contradicted`, or `shares_issued`: the
"?" mark above) is not shaded and cannot light the row: AMOD's "630.9K?" after its 2026-10-01 8-K stays plain.
The news flame's heat (fresher news, hotter flame) is `NewsCell`'s,
unchanged. The cell shades stay on a selected or hovered row; the whole-row tint gives way to both.

## The kind of security (ADR 055, operator 2026-10-14)

Yahoo's fundamentals read (`fundamentals.fetch_fundamentals`, and so the ticker detail's `fundamentals`) adds
`quote_type: string | null`, Yahoo's `quoteType` as Yahoo writes it (`"EQUITY"`, `"ETF"`, ...; `null` when Yahoo gives
none or the read failed). The Live Trader bot reads it so an ETF -- which has no market cap -- passes its large-cap
rule (`bot.md`, "The Live Trader bot"). Nothing else reads it.

## The company's country (operator ask, 2026-10-12)

The operator: "i want to see if tickers are USA/Israeli/hongkong/chinese.. etc, elaborated by their own flag
icons". Yahoo's fundamentals read (`fundamentals.fetch_fundamentals`; the ticker detail's `fundamentals`, REST
and the socket's `detail_update`) adds `country: string | null`, Yahoo's `country` as Yahoo writes it ("United
States", "Hong Kong", "China", "Israel"), and `country_code: string | null`, its ISO 3166-1 alpha-2 code ("US",
"HK", "CN", "IL"). The code comes from `fundamentals.country_code` (pure): the name is matched, case, accents and
punctuation aside, against CLDR's English name of each code the desk has a flag for, or a listed other spelling
(`constants_countries.py`: "Hong Kong" for "Hong Kong SAR China", "Czech Republic" for "Czechia"). Both are
`null` when Yahoo gives no country or the read failed; the code alone is `null` for a name that matches none. A
code is never guessed from the exchange, the ticker or the company's name.

It is where the company is run from, Yahoo's headquarters address, not where it is incorporated: a company run
from Shanghai through a Cayman Islands holding company reads China (NIO, JFIN), and PDD reads Ireland, where
Yahoo puts its headquarters.

On the desk the Trader's Stock Quote head shows the country's flag beside the symbol, "Headquarters: Hong Kong
(Yahoo)" on hover. The flags are `country-flag-icons` (MIT) SVGs in their own chunk, loaded on first use:
Windows draws no emoji flags. A country with no code shows a globe that names it; a read with no country shows
a dim globe that says so ("Country not known: Yahoo gives no headquarters country"); nothing shows until the
fundamentals arrive. Display only: no gate, score or bot reads it, and scanner rows do not carry it.

## Scanner leaderboard: recorded, reconstructed, played back (ADR 023, operator decision 2026-09-22)

Owner `backend/leaderboard/`; store `leaderboard.sqlite3` (`PRAGMA
user_version=3`, unknown versions refuse; a version-1 or -2 store is migrated
in place by creating the two catalyst tables below and adding the `rows`
columns `float_contradicted` / `shares_outstanding` (#532) -- nothing existing
is rewritten, and a row stored before reads both as `null`) under `NOVA_LEADERBOARD_DIR`, else
`F:\Nova\leaderboard` when F: is mounted, else `<cache_dir>/leaderboard` --
beside, never inside, the capture root or the historical downloads. One
**leaderboard row** per symbol per minute per board:

`{symbol, minute_ts, board, source, rank, price, prev_close, change_pct,
volume, rvol, rvol_basis, float_shares, float_contradicted, shares_outstanding,
has_news, news_first_seen_ts, halted, gap_pct, exchange, market_cap, catalyst}`
-- `minute_ts` is a whole-minute epoch second
and the row is the board **as it stood at `minute_ts`** (a reconstructed row
uses only minute bars that closed by then; a recorded row is the desk's board
snapshotted within `LEADERBOARD_RECORD_SETTLE_SEC` after it). `source` is
`recorded | reconstructed`; `board` is `gappers | gainers | losers |
afterhours | large_cap` (recorded: the desk's lists through
`scanner_surface.surface_rows`, so blocklisted names never appear); a
reconstructed day writes `market` (the whole market, shown as Gainers),
`losers` and `gappers` ("A rebuilt day's lists" below). `change_pct` is a fraction against the
prior close, computed from `price` and `prev_close` and `null` when either is
unknown (a `close_fallback` row has no print: `price` / `change_pct` null).
`rvol_basis` is `daily_avg` (the desk's RVOL: volume over the average daily
volume) or `time_of_day_20` (volume so far over the same-minute average of the
prior 20 sessions); two bases are never compared. `float_shares` is as known
that day or `null`; `float_contradicted` (`boolean | null`) and
`shares_outstanding` are a recorded row's float check as the desk row carried
it that minute (#532, "Float credibility and short-interest dates"; a row
recorded on 2026-09-24 before the short-interest warning was split out may
carry `true` for short interest above the float alone),
`float_contradicted` `null` without a float; a reconstructed row carries
neither. `has_news` / `news_first_seen_ts` only from news seen by
that minute. Every unknown is `null`, never a placeholder. `halted` is derived
at read time from the halt log: `true` while a logged halt is open, `false`
only for a recorded minute whose halt feed was answering, else `null` (a live
row states it by the same rule from the live sources: "Live rows state their
halt" above).
`catalyst` is derived at read time too ("Catalysts in playback" below).

**Catalysts in playback** (#498). The research backfill's store is never read
by the backend (ADR 024), so `research/catalysts/export_leaderboard.py` copies
what playback needs into this store, per symbol-day it holds (its `targets`):
`catalyst_checks (session_date, symbol, window_start, window_end,
sources_answered, rules_version, exported_ts)` -- the window (the prior
session's 16:00 ET close to 20:00 ET) and the sources whose check was `ok`,
comma-joined, `''` when none looked -- and `catalyst_items (session_date,
symbol, item_id, published_ts, source, publisher, title, url, kind, category,
strength, dilution, rules_version)`, every item naming the symbol in that
window labelled by `catalysts/classify.py` at the export's rules version
(labels, not article text; Finnhub's Benzinga copies left out, #516). The
export replaces each symbol-day whole, one session day per transaction; it is
the tables' only writer. A board read gives each row `catalyst: verdict | null`
in the live desk's wire shape (`catalysts/live.WIRE_KEYS`), computed by
`leaderboard/catalyst_verdicts.py` with `classify.verdict_from_labels` -- the
live verdict's own ranking -- from the items published after the window opened
and at or before `at` (never after; the window's end when `at` is later), so
`rules_version` is the export's. `null` when the symbol-day was not exported,
or when no source looked and nothing was published by `at` -- unknown, never
"no news"; a checked symbol with nothing published yet is `none_found`.
`news_pending` / `halt_code` come from this store's `halt_events` (a Nasdaq T1
/ T12 halt that started inside the window with no resumption logged by `at`).
On the desk, after a merge that changes the rules or a new fetch, the operator
runs `py -3 research/catalysts/export_leaderboard.py` (research store
`F:\Nova\catalysts\catalysts.sqlite3`, leaderboard store
`F:\Nova\leaderboard\leaderboard.sqlite3`; `--db` / `--since YYYY-MM-DD`).

**Gap policy.** The recorder runs whenever the backend runs -- no button --
and writes, each minute 04:00-20:00 ET on exchange days, one `minutes` row
(`run_id`, `feed_live`, `halt_feed_ok`) and one `coverage` row per board
(`state: live | frozen | unavailable | feed_down`, `row_count`); a
reconstructed day writes `coverage` per board with `state: rebuilt` (`frozen`
for its Gappers from 09:30). A minute without a
`minutes` row was not recorded. Playback never carries a board across a gap:
the board at a playhead inside one is `null` with `gap: {reason, start, end,
stop}`, `reason` one of `not_running | feed_down | not_recorded |
outside_session` (`start` / `end` null for `outside_session`), `stop` --
for `not_running` -- `shutdown` (Nova was closed) | `unexpected` | null.
`runs` rows (`run_id`, `started_ts`, `last_beat_ts`, `stopped_ts`,
`stop_reason`) say whether Nova closed or stopped unexpectedly. Rows are
enqueued, never written on the IB loop (ADR 010).

**Halt / LULD log.** `halt_events` rows `{symbol, ts, event: start | end,
kind, code, source: ibkr_ticker_halted | nasdaq_trade_halt_rss,
session_date}` from IBKR tick 49 transitions and Nasdaq Trade Halt RSS rows.
A halt is never inferred from a gap in the prints.

**One ranking** (`leaderboard/ranking.py`, pure): qualify, then order by
`change_pct` (ties: volume, symbol; worst first under `worst_first`). Playback's `leaders`, the S5 offline
universe, the rebuild and live auto-record call the same function; presets are
`BOARD_RULES`, `LEADERS_RULES` ($3-10, float <= 10M or unknown, volume >=
100k, top 3), `S5_RULES` (top 3 with `time_of_day_20` RVOL >= 5),
`LOSERS_RULES` (a known change under 0, worst first) and `GAPPERS_RULES` (the
live premarket Gappers floor, `ibkr/gapper_view.row_qualifies`: price >=
`SCANNER_MIN_PRICE`, `change_pct * 100 >= GAPPER_MIN_GAP_PCT`). Under
`LEADERS_RULES` a contradicted float (#532) qualifies only on shares
outstanding <= 10M and is otherwise refused `float_contradicted` -- an unknown
float is admitted, a contradicted one is not, because its own counts say it is
likely larger than shown; a row without the check (reconstructed, or recorded
before schema 3) is judged as before. Playback and auto-record read the same
stored check, so they still agree on who led. A
recorded row's `rank` is the desk's own order of that list (Losers stay
worst-first); a reconstructed row's `rank` is its board's: `BOARD_RULES` on
`market`, `LOSERS_RULES` on `losers`, `GAPPERS_RULES` on `gappers` (from 09:30
the 09:30 order).

**A rebuilt day's lists** (ADR 023 amendment 2026-10-06; operator report:
"Don't we already have the data for this day ... Why do we not see gainers,
losers, and gappers for that hour?"). A rebuilt day kept only `market`, the top
100 risers each minute, shown as Gainers: 2026-09-09 held no row under 0% at
07:00, 09:45 or 16:30, so it had no Losers, and nothing projected its Gappers.
`research/leaderboard` writes three boards per minute from the same rows (every
universe symbol with a closed bar by the minute):
- `market`: the top `--top` by `BOARD_RULES`, plus every `LEADERS_RULES` /
  `S5_RULES` pick (unchanged);
- `losers`: the bottom `--top` by `LOSERS_RULES`, ranked 1 = worst;
- `gappers`: before 09:30 the top `--top` by `GAPPERS_RULES`, `gap_pct` the
  move (the live list's own number before there is an open); from the 09:30
  minute, built from premarket bars only, its membership and order are frozen
  as the live list freezes, and each later minute reprices those symbols
  (`state: frozen`).

Each board writes a coverage row every minute, so an empty list reads as empty,
never as not rebuilt. On the desk a rebuilt day fills Gainers, Losers and
Gappers; Losers and Gappers on a day rebuilt before say so. Large Cap is not
rebuilt, and says why: it needs a market cap as of the day, which the files do
not carry.

**A rebuilt day's After Hours** (operator ask 2026-10-12: "check the
gappers/gainers/after hours in the sim"). From the 16:01 boundary -- the 16:00
bar, the first after-hours bar (the minute files carry no closing cross), has
closed -- a fourth board, `afterhours`, rebuilds what the live list is made of:
- IBKR's after-hours scan (`TOP_AFTER_HOURS_PERC_GAIN`): the 50
  (`AFTERHOURS_SCAN_ROWS`) biggest moves since the regular close among the
  symbols whose latest closed bar is an after-hours bar, measured against the
  session's own official close (its `day_aggs` file -- read for these minutes
  only; nothing before 16:01 reads it);
- then the live list's rule and order on those (`AFTERHOURS_RULES`, as
  `afterhours_discovery.build_afterhours_rows_from_ibkr_gainers` filters and
  `ibkr/discovery._get_movers` sorts): $0.50 or more, up `GAPPER_MIN_GAP_PCT` on
  the day against the prior close, the biggest move on the day first.

A row is shaped like every rebuilt row (`prev_close` the prior session's close,
`change_pct` against it). It rebuilds the scan, not the live table's history: a
recorded After Hours list keeps a symbol that qualified earlier and reprices it,
so the two can differ. A day whose own `day_aggs` file is not on disk writes no
`afterhours` board. A day counts complete for `--skip-complete` only when
`market`, `losers` and `gappers` cover its 960 minutes and `afterhours` its 240
(16:01-20:00, `REBUILT_BOARD_MINUTES`), so a day rebuilt before (or before its
day file landed) is rebuilt again. Before 16:01 the desk's After Hours tab on a
rebuilt day says the list starts at 16:00 ET; on a day rebuilt before After
Hours existed it says so.

**A rebuilt day's Gappers by the second** (ADR 023 amendment 2026-10-13;
operator: "how do we make this more accurate", then "I would like this to be
implemented end-to-end"). The minute board steps once a minute: on 2026-09-01
07:00-09:30 its top 10 was out of date in 70% of the seconds and 18 stocks were
gappers for up to 54 s without being on the board at either end of that minute.
Owner `backend/leaderboard/seconds/`. A day's Gappers by the second is built
once, on the desk's request, in its own process (`python -m
leaderboard.seconds.worker --date D` / `nova-api.exe --board-seconds --date
D`, below normal priority, memory capped), one day at a time: a request for
another day ends a running build (`stopped`), and so does the backend shutting
down (`job.stop_all` from `app_lifespan`, which waits for it, even after a
failed bootstrap), so a build never outlives its backend; asking again starts it over. A file the build needs to see
every stock that can be on the list -- `tickers.json`, Massive's `splits.json`,
the prior session's day bars -- that cannot be read fails the build with the
reason, never a list that quietly leaves those stocks out (an absent
`splits_confirmed.json` means none confirmed).
- **Who can be on the list inside minute m** (the seconds `[m, m + 60)`, m from
  04:01 to 09:29): every common / ADR stock whose price as of m, or the high of
  its minute bar starting at m, clears `GAPPERS_RULES`. A price inside the
  minute is at most that bar's high, so no other stock can qualify in it. From
  09:30 the list is the stored 09:30 freeze, members at their 09:30 rank.
- **As of m** (`price`, `volume`): computed from the day's minute file exactly
  as the rebuild computes a row -- the close of the last bar closed by m and
  the running volume -- with the prior close the rebuild stored for the stock
  that day. A stock the store holds on no board that day gets the prior
  session's day-bar close, split-adjusted as the rebuild does (Massive's
  `splits.json` plus `splits_confirmed.json`, Massive's entry winning a tie),
  and only when `tickers.json` lists it as `CS` / `ADRC`. So the list at second
  m is the stored minute board.
- **At second s** in minute m: a stock's price is the last price-setting print
  (`sim/massive_files.sets_price`) in `[m, s)` -- SIP time, then sequence
  number -- else its price as of m; its volume is its volume as of m plus every
  trade in `[m, s)` (cancels and errors are no trade). Before 09:30 the list is
  `rank_rows(GAPPERS_RULES)` over those stocks, the top
  `LEADERBOARD_ROWS_PER_BOARD_MAX`, `gap_pct` the move; from 09:30 the frozen
  members in their 09:30 order, repriced. A print at 07:45:01.3 is first seen at
  07:45:02 (the minute board's own rule: only what closed by then).
- **A row** is the leaderboard row of that minute's stored board with `price`,
  `prev_close`, `change_pct`, `gap_pct`, `volume` and `rank` of the second, plus
  `second_ts` (s). `rvol`, `float_shares`, `exchange` come from the stock's stored
  row of minute m (`gappers`, else `market`, else `losers`) -- `rvol` stays the
  minute's, so its `rvol_basis` is unchanged. A stock the store holds on no board
  at m takes `exchange` and `float_shares`, facts of the day, from minute m + 60,
  and its `rvol` is `null` (the next minute's counts volume after s);
  `has_news` is the minute's, or `true` once the next minute's
  `news_first_seen_ts` is at or before s. `halted` and `catalyst` are read at s
  as the minute board reads them at `at`.
- **The trades** are read only for those stocks, through the day file's seek
  index; a day file with none gets one first (`massive_index.build`), and a bulk
  index build holding that file's lock is waited for, never duplicated. A stock
  on the list only before 09:30 is read until the end of its last minute there.

Persisted state (persisted-state.mdc). Owner `leaderboard/seconds/store.py`, the
only writer, under `<leaderboard root>/seconds/`:
`<date>.gappers.sqlite3` (`PRAGMA user_version=1`) is written whole as `.part`
and renamed, so it is whole or absent: `meta(key, value)` -- `schema_version`,
`built_ts`, `fingerprint` and the build's `summary` JSON; `candidates(minute_ts,
symbol, rank, price, volume, prev_close)` -- the stocks of each minute, `rank`
the frozen rank from 09:30 and `null` before; `seconds(symbol, ts, price,
volume)` -- one row per second the stock traded inside its minutes, `price` the
second's last price-setting print (`null` when none set a price), `volume` the
second's trades. `<date>.gappers.json` is the build's job: `{schema_version: 1,
date, board: "gappers", status: "queued" | "building" | "ready" | "failed" |
"stopped", stage, done, total, started_ts, updated_ts, finished_ts, error,
summary}` -- `stage` one of `inputs | index | trades | writing`, `done` / `total`
the stocks read. A `building` job not rewritten for
`LEADERBOARD_SECONDS_STALE_SEC` belonged to a process that died and reads
`failed`. Invalidated when the rebuilt day changes: `fingerprint` is a SHA-256
over everything a build reads from the store -- every rebuilt Gappers row of the
day (`minute_ts, symbol, rank, price, volume, prev_close`) and every stored
stock's `(symbol, prev_close)` that day (about a second), written
`<LEADERBOARD_SECONDS_LOGIC_VERSION>:<sha256>` -- and a request that finds another builds the day again. The logic
version moves when how a build counts changes (2, 2026-10-24: the auction repeat records left the volume, #1220), so
a day built by older code reads stale (#1219). An unknown `schema_version` (either file) is never read and the day
is built again. `summary`: `{candidates, from_outside_store, stocks_read,
seconds_rows, read_indexed, checked_minutes, agreed_minutes, disagreements:
[{minute_ts, stored, by_second}] (at most 20), build_sec}` -- each minute's list
at its first second checked against the stored board.

**Routes.** `POST /api/leaderboard/{date}/seconds` asks for the build (nothing
when ready, building or queued) and `GET /api/leaderboard/{date}/seconds?at=`
reads it: `{schema_version, date, board: "gappers", status, reason, stage, done,
total, error, summary, at, second_ts, minute_ts, state: "rebuilt" | "frozen" |
null, rows: [row]}`. `status` is the job's, `none` before any request, or
`unavailable` with `reason` (a day Nova recorded -- that is the desk's own list,
kept per minute -- a day rebuilt without Gappers, or a day file not on disk).
`rows` only while `ready` and `at` falls in `[04:01, 20:01)` ET, else `[]` with
`second_ts` null. A `ready` file whose `fingerprint` no longer matches the stored
rebuilt day reads `none` with that `reason` and no rows, until asking builds it
again; a read compares the last reading of the store, re-read in the background
once it is older than `LEADERBOARD_SECONDS_FINGERPRINT_TTL_SEC` (the first check
of a day reads it at once), so no read waits on it. The Scanner on a rebuilt day
asks for the build once a day (a request that failed is asked again every 2 s,
and nothing is read until one lands; only `unavailable` is final; a read that
answers `none` after an accepted request asks again, which rebuilds a replaced
day; a ready list is read again every 30 s with the playhead paused),
reads the Gappers list each playhead second while it is ready, and keeps the
minute board until then; its header says `· by the second` on Gappers, or the
build's progress while it runs. Gainers, Losers and After Hours stay per minute.

**A rebuilt day's HOD Momo alerts** (ADR 023 amendment 2026-10-14; operator report: Sim on 2026-08-12, a
Massive-rebuilt day, and the HOD strip empty -- "I wanted to feed it from the correct pipeline so it behaves like
real life. That's the entire point of the simulation"). A day Nova kept no HOD Momo record of is rebuilt by HOD
Momo's own engine (`hod_momo.on_trade_update`), fed what it would have been fed live. Owner
`backend/hod_momo_rebuild/`. Built once per day on the desk's request, in its own process (`python -m
hod_momo_rebuild.worker --date D` / `nova-api.exe --hod-rebuild --date D`, below normal priority, the Gappers-by-the-
second memory cap), one day at a time; asking for another day, or the backend shutting down, ends it (`stopped`).
- **Who is watched** (`watch.py`): live HOD Momo evaluates only its active set, `hod_momo_active.build_active_set`
  over the Gappers, Gainers and After Hours lists (ADR 008). Each minute the same function runs over that minute's
  rebuilt boards -- `gappers`, `afterhours`, and `market` in the Gainers place cut to the live scan's 50 rows
  (`HOD_MOMO_REBUILD_GAINER_ROWS`) -- and a stock holds an L1 line for the minutes it is in the set. The reserved
  block (the bot's stocks, the hot list, Former Momo) was the operator's that day and is not on file: it stays
  empty, so live movers have every slot.
- **What it hears** (`ticks.py`): IBKR's L1 line conflates prints, one last-price tick per
  `HOD_MOMO_REBUILD_L1_TICK_SEC` (0.25 s). From the day's Massive trades (`inputs.TradeRead`, cancels and errors
  left out), each interval holding a price-setting print (`massive_files.sets_price`) gives one tick at the
  interval's end, its last price, with the day's volume (every trade) and the day's high (every price-setting
  print) so far. Ticks only while the stock holds a line; volume and high run all day, as IBKR's day counters do.
- **What it knows** (`daily.py`), set when a stock first gets a line, as production seeds a new name: the
  session-high floor from its minute bars closed by then (built from the same prints) and its prior close (the
  rebuilt row's); the surge buffer from those bars; average volume -- the mean whole-session day-bar volume over the
  63 sessions before the day (Yahoo's `averageVolume` is a 3-month average) -- and the 52-week high -- the highest
  day-bar high over the 252 sessions before the day, never the day's own -- from Massive's `day_aggs`,
  split-adjusted with Massive's list plus the SEC-confirmed splits. The float is **SEC shares outstanding filed
  before the day** (`float_basis: "sec_outstanding_prior_day"`; `day_movers.floats.sec_shares(..., before=True)`):
  the movers store's newest count filed by the calendar day before, reported as of at most 120 days before the day
  (`DAY_MOVERS_SEC_SHARES_MAX_AGE_DAYS`), put on the day's share basis through the store's splits -- one executing
  on the day itself included. It is set as the snapshot's float and its shares outstanding (`float_contradicted`
  null). A float cannot exceed shares outstanding, so the count is an upper bound: at or under a `max_float` line
  it proves the float is; over the line the float is unknown and the strategy does not fire, as live with an
  unknown float. A floor cannot be proven from an upper bound, so every strategy with a `min_float` line sits out
  the run (the Medium Float strategies by default; `summary.floor_unproven` lists them). A stock with no count on
  file has an unknown float. Until 2026-10-20 the float was Yahoo's float on the day of the build (`yahoo_now`), a
  look-ahead for any past day; `HOD_MOMO_REBUILD_LOGIC_VERSION` 2 makes those builds out of date. Version 3
(2026-10-24, #1219) does the same for builds whose day volume still counted the auction repeat records (#1220). Change is measured
  from the prior close on every tick; the gap from 09:30, from the day's day-bar open, as IBKR's open tick exists
  only from the open.
- **The engine** runs with the operator's HOD settings and blocklist and nothing else of today's, on a clock pinned
  to each tick (`hod_momo_replay.pinned_clock`); its consolidation queue is flushed at every tick, as the live
  0.25 s flush loop does, and once more after the day's last tick at the last open burst's end. It never writes the
  live desk's HOD files: every `save_hod_momo*` and every hand-off to the writer thread (`submit`, `submit_alerts`,
  `submit_highs`) are no-ops for the run (`engine.no_saves`), so nothing queued can run after they are restored.

Persisted state (persisted-state.mdc). Owner `hod_momo_rebuild/store.py`, the only writer, under `<leaderboard
root>/hod_momo/`, each file written whole (temp, rename): `<date>.alerts.json` `{schema_version: 1, date,
built_ts, fingerprint, float_basis, summary, alerts}` -- `alerts` oldest first in `alert_to_dict`'s shape;
`summary` `{watched, watched_minutes, prints, ticks, alerts, pending_unflushed, with_float, with_avg_volume,
with_52wk_high, floor_unproven, index, build_sec}` (`with_float`: stocks with an SEC count; `floor_unproven`: the
strategy ids that sat out) -- and `<date>.job.json` `{schema_version: 1, date, status: "queued" |
"building" | "ready" | "failed" | "stopped", stage: "inputs" | "index" | "trades" | "engine" | "writing" | null,
done, total, started_ts, updated_ts, finished_ts, error, summary, fingerprint}` (`done` / `total`: stocks while
reading trades, ticks while running the engine). `fingerprint` is `<logic version>:<boards>:<settings>` -- a SHA-256
over every `gappers` / `afterhours` / top-50 `market` row of the day and one over the HOD settings as
`/api/hod-momo/config` serves them plus the blocklist -- so a build reads out of date when the rebuilt boards, the
operator's HOD settings or `HOD_MOMO_REBUILD_LOGIC_VERSION` change, and is built again when asked. An unknown
`schema_version` (either file) is never read. A `building` job not rewritten for `HOD_MOMO_REBUILD_STALE_SEC`
belonged to a process that died and reads `failed`. `updated_ts` and `built_ts` are the wall clock even while the
engine pins `time.time` to the replayed day (until 2026-10-20 the engine stage stamped the replay's time).

**Route.** `POST /api/hod-momo/history/{date}/rebuild` asks for it: the job, or `{status: "unavailable",
reason}` -- Nova recorded HOD Momo that day, the day has no rebuilt boards, or its Massive trades or day-bar file is
not on disk -- and the history read says the same `unavailable` whenever nothing was asked for and one of those
holds, so the desk never asks for a day that cannot be built. The history route serves the rebuilt alerts
("Routes" below). On the desk, a Sim day whose history says `recorded: false` asks for the rebuild (again at most
every 5 s while it reads `none` or `stopped`; never after `failed`, and never again once an ask answers
`unavailable` or `failed`, whose reason it shows), reads the history every 2 s while it runs, and says so on the strip, the Focus rail and the count
("Rebuilding HOD Momo alerts from D's trades: running HOD Momo 40%…"); a rebuilt day's feed word is `rebuilt
HH:MM`, its title naming the source and the float.

**Many rebuilt days in a row** (2026-10-20, for the signal table's history). `python -m hod_momo_rebuild.batch
--start D1 --end D2 [--workers N] [--oldest-first]` builds every calendar day of the range, newest first, each in
the desk's own worker process (`job.spawn`: `worker_command`, below normal priority, the same memory cap), at most
`N` at once (default 1; a busy day is about 12 million prints, so mind the cap times `N`). It skips, with the
reason, a day the desk would refuse (`job.unavailable_reason`, or no rebuilt boards), a day whose build is ready
and current (its `fingerprint` against the boards and the HOD settings now) and a day another process is building
(an active job rewritten within `HOD_MOMO_REBUILD_STALE_SEC`), so running it again resumes where it stopped. A
`STOP` file in `<leaderboard root>/hod_momo/batch/` starts no further day: the days already running finish, then
the batch removes the file and ends. Each day's outcome and timing (`build_sec`, wall seconds, prints, alerts) is
one line of `<leaderboard root>/hod_momo/batch/batch-<started>.log`, with the count of days built, skipped and
failed and the median build time at the end; the workers' own logs are `hod_rebuild.log` / `.err` in the log
directory. It writes nothing but the job and alerts files `store.py` owns and its log.

**Many days at once** (2026-10-12). The live recorder gives up on a write after
`LEADERBOARD_SQLITE_TIMEOUT_SEC` and loses that batch (`leaderboard/queue.py`),
so a many-day rebuild never writes the store directly while the desk records:
`build_leaderboard.py --db <staging>` builds into its own store (several in
parallel), and `research/leaderboard/merge_rebuilt.py` copies each day whole in
one staging store and not whole in the store, 10 minutes of the day (rows and
coverage, after deleting an older rebuild's rows of those minutes) per
transaction with a pause between them. Massive's split list is the research
store's table (from June 2021) and the reference archive's `splits.json` (from
2016) together, the store's row winning a tie (`lb_io.load_splits`).

**Splits a rebuild confirms from SEC filings** (#772). A rebuilt day adjusts its
prior close and RVOL lookback for the splits in Massive's split list, so a split
missing there reads as a fake mover: PHGE's 1-for-10 reverse split on 2026-09-09
read +925%. `research/leaderboard/confirm_splits.py` adds the splits SEC filings
prove, and only those:
- **Suspects.** For each pair of sessions in a span, a common / ADR ticker whose
  open is at least 1.8x, or at most 0.7x, the prior close, with no split listed
  between them.
- **Filings.** The ticker's 8-K / 8-K/A with Item 5.03 or 3.03, or 6-K / 6-K/A,
  filed from 60 days before to 3 days after the session. The list comes from the
  bulk `submissions.zip` on F: (the live submissions JSON past the file's date);
  the documents (primary, then EX-99) are fetched from SEC and cached by accession.
- **What confirms.** A sentence about a reverse / forward split or a share
  consolidation states a ratio outside any range ("one-for-ten reverse stock
  split"); several ratios in a filing (a past split mentioned) leave the one the
  price agrees with. The split-adjusted open must be 0.5-2x the prior close, and
  a date the filing names beside "effective" / "split-adjusted" / "begin
  trading" must fall after the prior session and by the session. With no such
  date the band is 0.67-1.5x; a filing that names only other dates is refused.
  A suspect whose ticker has a split listed within 10 sessions is reported,
  never added: it would adjust twice.

Confirmed splits live in `F:\Nova\leaderboard\splits_confirmed.json` (beside the
store, `NOVA_LEADERBOARD_DIR`): `{schema_version: 1, updated_at, spans: [{start,
end, checked_at, suspects, with_filings, confirmed, refused}], splits: [{ticker,
execution_date, split_from, split_to, cik, form, items, accession, filed, url,
ratio_text, date_match: boolean | null, prev_session, prev_close, open,
price_ratio, adjusted_ratio, volume_ratio}], refused: [{ticker, execution_date,
accession, reason}]}` -- `split_from` / `split_to` in Massive's convention (a
1-for-10 reverse split is 10 / 1), `date_match` null when the filing names no
effective date. A run replaces its span's entries and keeps every other; an
unknown version refuses. `lb_io.load_splits` adds them to Massive's list
(Massive's entry wins on the same ticker and day), and `spot_check.py` reads
them too. The tool prints the rebuilt days a new split touches -- its day, and
the next 20 sessions the ticker traded (the RVOL lookback) -- for
`build_leaderboard.py --dates`.

**Routes.** `GET /api/leaderboard/days` -> `{schema_version, store: {path,
ok, error}, days: [{date, recorded: {minutes, first_ts, last_ts, boards} |
null, reconstructed: {minutes, first_ts, last_ts} | null}]}` newest first.
`GET /api/leaderboard/{date}?at=<epoch>&source=` -> `{schema_version, date,
at, source, minute_ts, covered, gap, boards: {BOARD: {state, rows[]}},
leaders: {board, symbols[], rules}, catalyst_symbols}` -- the board at the latest minute at or
before `at` (never after); `source` defaults to `recorded` when that day has
one, else `reconstructed`; `catalyst_symbols` counts the day's
`catalyst_checks` rows (`0`: no catalysts on file for the day, and the
Scanner's Catalysts tab says so in Sim). `GET /api/leaderboard/{date}/coverage?source=` ->
`{date, source, session_open, session_close, spans: [[start, end], ...],
gaps: [{start, end, reason}]}` (whole epoch seconds). `GET
/api/leaderboard/{date}/halts?until=<epoch>` -> `{date, events[]}`. `GET
/api/hod-momo/history/{date}` -> `{date, recorded, source, alerts, error,
rebuild}` and accepts `?until=<epoch>` (alerts raised at or before it, by
`created_ts`, else `timestamp`). `recorded` is `false` when Nova holds no HOD
Momo snapshot for the day -- it kept no HOD Momo record then -- and such a day
serves its rebuilt alerts once their rebuild is ready and current ("A rebuilt
day's HOD Momo alerts" above): `source` is `recorded`, `rebuilt`, or `null`
when there are none to show; `rebuild` is `null` on a recorded day, else
`{status: "none" | "queued" | "building" | "ready" | "failed" | "stopped" |
"unavailable", reason, stage, done, total, error, summary, float_basis}`. Until
one is ready the strip and its count say the rebuild's progress, failure or
absence, never "No alerts raised" or "0 alerts" (operator rule, 2026-10-12). `true` with no alerts
is a recorded day with none raised by `until`; `error` names a snapshot on file
that could not be read (`alerts` then empty, and the desk says it did not load).
Until 2026-10-12 the reply was a bare list; the desk still reads one (an older
backend) and then cannot tell the two apart. A malformed date answers `{}`. `GET /api/history/dates?type=all` lists every date with any saved
board; `type=movers` reads the `gainers-` / `losers-` files. `/api/ibkr/status`
adds `leaderboard_recorder: {recording, ok, error, since, run_id}`.

**Auto-record is retired (ADR 071, operator 2026-11-12 and 2026-11-13).** It recorded the setups of the templates
in play (`trade`, `near`, `armed`) inside their arming windows and, 07:00-10:00 ET, the top
`LEADERBOARD_AUTO_RECORD_TOP_N` `LEADERS_RULES` names of the live Gainers board, on any free Level 2 line, and gave a
line back when the operator opened Level 2 elsewhere (ADR 023, ADR 041). On 2026-11-13 it held all 3 lines at 13:51
ET on stocks whose setups had ended. Now only three lanes hold lines -- yours, Claude's seat's, the bots' -- and
recording follows them (`market-data.md` "Three lanes", `recording-and-replay.md` "Recording follows the lanes").
The setup picker (`trade` before `near` before `armed`, a short only at On, never a watch-only setup) moves to the
bots' lane, narrowed to the setups a bot may buy; that lane is the brain's now and the picker is gone (ADR 072). Its restart file `auto-record.json` is no
longer read; segments it ended keep `reason: "auto"`.

**The recording switch** (operator ask 2026-10-14: "i need a way to turn off the recording"; owner
`leaderboard/auto_record_switch.py`, kept under its name so the saved file still reads): `auto-record-switch.json` in
the operator cache, `{schema_version: 1, mode: "on" | "off_today" | "off", day: "YYYY-MM-DD" | null, set_at:
number}` -- `day` is the desk day (from 04:00 ET, `practice.clock.day_start_ts`) an `off_today` was chosen on.
Rewritten on every change; `off_today` reads as `on` from the next 04:00 ET; no file reads as `on`; an unknown
version or an unreadable file reads as `on`, logged and stated in `error`, never a silent guess. It now switches the
lanes' recording. `POST /api/auto-record {mode}` saves it and answers `{lanes, recording_switch, stopped:
string[]}` (`stopped`: the lanes' recordings turning it off ended, planned, `reason: "lane"`); it never touches a
recording the operator started, nor a lane's lines. `NOVA_AUTO_RECORD=0` in `.env` still holds it off whatever the
file says: the switch then reads `off` with `source: "env"`, and a POST answers 409 saying how to free it.
`/api/ibkr/status` adds `recording_switch: {mode, source: "operator" | "env" | "default", day, until: number | null,
error: string | null}` (`until`: when an `off_today` turns back on, epoch seconds); `/api/diagnostics` adds the
`leaderboard_recorder` and `lanes` rows (group `recorder`).

**Retention: keep everything, guard the drive** (operator decision on #485,
2026-09-24). Nothing deletes leaderboard rows automatically -- recorded days
cannot be replaced, a rebuild takes about a minute a day, and SQLite gives no
space back without a `VACUUM` of the whole file. The store grows about 6-9 GB
a year. The `leaderboard_recorder` row's `evidence` adds `store_bytes`
(`leaderboard.sqlite3` plus its `-wal`; `0` before the store exists),
`free_bytes` (free space on the store folder's volume, `shutil.disk_usage`)
and `disk_error` (`string | null`), read on the checklist's worker thread. The
row is `warn` under `LEADERBOARD_FREE_WARN_BYTES` (50 GB) free and `fail`
under `LEADERBOARD_FREE_FAIL_BYTES` (10 GB), with the room left and the fix
(free space, or move `NOVA_LEADERBOARD_DIR`); a size or free space that cannot
be read is `unknown` with the reason, never `ok`. The drive's verdict only
ever makes the row worse: a write failure stays `fail`, and with room to spare
the row reads as before.

**Sim day.** `POST /api/sim/clock {session_date: "YYYY-MM-DD" | null}`
re-dates the Sim clock with nothing loaded -- any loaded replay, of that day or
another, is unloaded (never deleted) so the clock opens the full 04:00-20:00
session (operator decision 2026-09-22) -- and parks it paused at
`SIM_DAY_JUMP_PARK_MIN_ET`; `null` returns to today, unloading a replay of
another date. Off the live edge the Scanner board and the HOD Momo strip read the
leaderboard and the alert history at the playhead; Live and Paper stay on now.
The Sim Day calendar marks, per day and each from its own source, a board
recorded by Nova, the operator's usable Session Records (`/api/capture/sessions`)
and a rebuilt board; a day with none, a weekend or a future day cannot be picked.
`/api/leaderboard/days` lists every day on file (`LEADERBOARD_DAYS_LIMIT` 2,500).

## Watchlist rows (operator decision 2026-09-23)

`GET /api/strategy/watchlist` entries keep `symbol`, `composite_score`,
`sub_scores` and `five_pillars`, and add the scanner row's own market facts --
`price`, `change_pct` (a fraction against the prior close, also past +100%),
`rel_volume`, `rvol_source`, `float_shares`, `has_news` (the scanner's article
flag) -- each `null` when unknown, never a placeholder, and `catalyst:
{verdict, category, strength, title, source, published_ts, news_pending} |
null`: today's verdict from `catalysts/live.py` (ADR 024), `null` while no
source has looked (unknown, not "no news"); `news_pending` is `boolean | null`,
`null` while Nasdaq's halt list is not answering (#897, `catalysts.md`). Asking queues the Alpaca fetch in
the background (`strategy/watchlist_catalyst.py`); the route never waits on
the network. The Watchlist table joins the setup board (`/ws/setups`) and the
bot allowlist by symbol on the client; nothing on the Watchlist places.

**Any symbol's pillars (operator ask 2026-09-23).** `GET
/api/strategy/watchlist/{symbol}` (owner `strategy/symbol_pillars.py`,
read-only, no network wait) answers `{note, symbol, source, rank, entry}` --
`entry` a watchlist entry as above, graded from the symbol's own scanner row
when a board holds it (`source`: `gappers` | `gainers` | `losers` |
`afterhours` | `large_cap`, surfaced exactly as the Scanner shows it), else from
its live L1 quote decorated the same way (`source: "quote"`: price, volume and
the line's tick-9 prior close from `ibkr.ticks.last_quotes`, whose rows add
`prev_close` once IBKR sends it; float / RVOL from the fundamentals cache; the
catalyst verdict read before grading). `rank` is its 1-based place on the
ranked watchlist, else `null`. A fact nobody holds stays `null` and its pillar
fails with that reason. The quote panel's Watchlist strip uses the ranked entry
when there is one and this route for every other symbol. Live answers add
`replay: null`.

**On a Sim replay desk** (operator report 2026-10-12: Sim on 2026-07-15 at 07:20
ET, GRML loaded, the strip graded today's GRML -- "$6.02", "16.4%", "1.5x",
"#22 of the Contenders" -- where the rebuilt board had it at $0.1875, #98) both
`GET /api/strategy/watchlist/{symbol}` and the whole Contenders list
`GET /api/strategy/watchlist` (#881) grade the replayed day's own board at the
playhead (`strategy/replay_pillars.py` over `leaderboard.playback.board_at` for
the Sim clock's day and playhead, `sim/replay_playhead.py`) and read nothing of
today's -- no scanner cache, fundamentals, live catalyst verdict or live
Contenders rank. For one symbol, `GET /api/strategy/watchlist/{symbol}` answers
`source: "replay"`, `rank: null`, `entry` graded from the row's price,
change and float (a rebuilt row's float is `null`, so its pillar fails "float
unknown"), its `catalyst` the row's verdict at the playhead (#498), and
`replay: {session_date, at, minute_ts, board_source: "recorded" |
"reconstructed", board, board_rank, rvol, rvol_basis, absent}`. Only a
`daily_avg` RVOL is graded as `rel_volume`; a `time_of_day_20` RVOL is another
measure (never compared across bases), so the RVOL pillar fails "daily RVOL
unknown -- 1.3x the same minute's 20-day average is another measure, not
graded" and its sub-score is 0. No row at the playhead is `entry: null` with
`absent` -- the board's gap reason (`not_recorded`, `not_running`,
`feed_down`, `outside_session`) or `not_on_board` -- never a grade from today.
The board search order is the live one with a rebuilt day's `market` board in
the Gainers place. For the whole Contenders list (#881), `GET
/api/strategy/watchlist` answers `{note, count, entries, source: "replay",
replay: {session_date, at, minute_ts, board_source, covered, absent}}` (`source:
"live", replay: null` on a live desk), ranking the replayed day's `gappers` and
`gainers` (`market` on a rebuilt day; `gappers` wins when a symbol is on both)
with the same replay grading rules and playhead-bounded catalysts; when the
board is uncovered (`covered: false`), `entries` is `[]` and `replay.absent`
names the gap reason (`not_recorded`, `not_running`, `feed_down`,
`outside_session`). On the desk (`strategy/useWatchlist.ts`,
`strategy/WatchlistTable.tsx`), `useWatchlist` clears stale entries and drops
late responses across source or playhead transitions, and the Contenders table
shows the replayed session date, playhead and `recorded` / `reconstructed`
source while distinguishing loading, read failure, missing board coverage and a
covered empty board. On the Sim venue the quote panel uses the ranked live entry
only at the live edge, names the replayed moment and board ("Jul 15 07:20 ET ·
graded from its rebuilt Gainers row (#98)") or says why there is no grade.

**The rest of that quote panel and the Trader quote off the live edge** (#881;
same report): the loaded replay's own symbol shows the replay's quote at the
playhead (`historicalQuoteDetail` / `captureQuoteDetail`), any other symbol the
empty Sim quote (`simEmptyQuoteDetail`); all three helpers and the scanner
panel share one replay company-fact and asset projection (`replayCompanyFacts`,
`replayAssetInfo` in `sim/historicalQuoteDetail.ts`): float, short interest,
market cap, the 52-week range, earnings and the volatile broker listing flags on
`asset` (`shortable`, `easy_to_borrow`, `tradable`, `marginable`, `status`,
margin requirements, attributes) are left out unless a historical source
supplies them for the replayed day, never inferred by reversing a split, and
both the scanner panel (`sim/replayPanelDetail.ts`), the Trader's quote stats
(`stock_view/StockViewQuoteStats.tsx`) and `TickerBrokerGrid` (when `listing` is
cleared to `null`) explain their absence; sector, industry, country, issuer
name/exchange/class and a split on or before the day stay. "Why it's moving"
already reads `not_read` there (`stock-read.md`); News is the replayed day's
(`catalysts.md`).

## The Top 9 pop-up (operator ask, 2026-10-26)

"add a pop-up with a 3x3 grid. It shows the top 9 for the gappers, for the gainers, and for the after-hours"; "when
we double-click, it opens in the trader. Just figure out that there's a single source of truth." Owner
`frontend/src/top_nine/` (approved mockup v1, `F:/Nova/design/top9-grid`). Display only: it places, sizes and
grants nothing.

**One owner of the lists, one owner of the Trader.** The pop-up is its own window (`?view=top9`; desktop: one
BrowserWindow, `electron/topNineWindow.mjs`, a second open focuses it; browser: the named popup `nova-top-nine`). It
opens no scanner socket and holds no Trader tabs:

- **Boards, desk -> pop-up.** The main desk window (`TopNinePublisher`, never a Trader pop-out float or the sample
  desk) reads its own scanner feed and publishes on the deskSharedPoll share `top-nine`
  (`nova.desk.poll.snap.top-nine` + BroadcastChannel `nova-desk-poll-top-nine`), only while a pop-up beats
  `nova.topNine.viewer` (ms epoch, every 2 s, stale after 6 s), checked every 1 s, sent on change and at least every
  4 s. Payload, `schema_version` 1:
  `{schema_version, source, asOf, lists: {gappers|gainers|afterhours: {rows: [{symbol, rank, changePct, price,
  volume, float, halted}], total}}}`. `asOf` is the board's minute (epoch seconds): the Sim playhead board's own
  minute, or now's minute live (so an unchanged board is not re-sent every second); every tile's chart ends there. `rows` are the first nine rows as the scanner serves them; `rank` is row index + 1, the
  same rule as the Trader's rank chip (`stock_view/quoteRank.ts`, `scannerListRows`); `total` is the whole list.
  `changePct` is the list's Change column as the scanner holds it, a fraction of the previous close (`0.7` =
  +70%); the tile shows it the way the Scanner does (`quoteFormat.fmtPct`). Unknown values are `null`, never a placeholder.
  `source` is `{kind: "live"}`, `{kind: "replay", label}` (the Sim playhead's board, labelled by `replayLabel`) or
  `{kind: "unknown", why}` with every list empty when the desk cannot rank (`rankUnknownWhy`: a saved board, a gap,
  loading or a failure at the playhead). The pop-up refuses another `schema_version` or a broken row, and never
  shows an envelope older than 10 s (a closed desk's leftover): it says it is waiting for the desk.
- **Open, pop-up -> desk.** A double-click publishes `open-request` on the Trader desk bus (ADR 011 amendment
  2026-10-26) `{symbol, sourceWindowId, requestId, targetWindowId?: last host, from: list}`. The host claims it
  (`claimDockTarget`), runs `openStockView(symbol, {from})` -- the preview-tab rule and `TRADER_MAX_LIVE_TABS` apply
  unchanged, and the Focus rail follows the list -- raises itself (desktop IPC `nova:focusWindow`), and answers
  `opened` with the same `requestId`. No answer in 600 ms: the pop-up says no desk window answered.

**Rank marks.** Each list's board is compared with the last one the pop-up saw: a stock whose rank changed is marked
up / down / new to the top nine (the first board marks nothing; a change of `source.kind` starts over). A mark is
full for 30 s (coloured border, filled rank box, `3 → 2` pill, a countdown bar) then a soft tint on the rank box to
2.5 min. Each switch (moves and the names that left) goes to the bottom "Switches" line, newest first, 30 kept per
list. Tiles slide to their new place (0.5 s).

**Sounds (operator ask, 2026-10-27).** On the list on screen only, under the switch `nova.topNine.sound` (prefStore,
default on; also the Moved up row of the header's sound menu, which sets the volume of both sounds, `desk-ops.md`, and the
pop-up follows a change made there) and the header mute: a two-note chime when a stock that is not muted moves up or comes into the top nine
(a stock moving down is the other side of someone's rise, so a muted stock's rise stays quiet), at most once per 30 s
-- a switch inside that window plays nothing and is not queued; and three short beeps when a stock that is not muted
shows `halted: true` and did not on the last board of the same list and source, which the 30 s does not hold back.
The first board after opening, a list change or a live <-> Sim change sounds nothing. A right-click on a tile mutes
or unmutes that stock for the desk's trading day (04:00 ET): `nova.topNine.muted` (prefStore, `{day: "YYYY-MM-DD",
symbols: [...]}`; another day's list reads as none). A muted tile shows a crossed bell; its marks and the Switches
line are unchanged.

**Charts.** Each tile draws the last 90 one-minute candles of `GET /api/ticker/{symbol}/bars?timeframe=1Min&limit=1000`
through the shared bars store, asked again every `CHART_REFETCH_SEC["1Min"]` (store-first on the backend, ADR 012 --
the history budget and its priorities are the backend's), with the desk's session VWAP (`sessionVwapPoints`, 04:00 ET
anchor) and a last-price tag at the board's `price`. A minute with no trade stays a hole. No Level 1, Level 2 or tape
line is opened for a tile.

**The LULD band (operator ask, 2026-10-27, approved mockup).** On **Gainers only** (`TOP_NINE_LULD_LISTS`), each
tile reads `GET /api/luld/{symbol}/trail` (the Trader's 1-minute band, ADR 047; `book-watch-and-luld.md`) every 3 s
and draws it the Trader's way: a rose line above
and below the candles that steps where the band moved, each step at its share of its minute, solid where exact and
dashed where approximate. The band in force is tagged at the right edge (`▲ 15.74` / `▼ 12.88`, `≈` when
approximate), held at the top or bottom edge when out of view, moved off the last-price tag when they meet; it never
widens the price scale. The route reads memory only, so a stock Nova holds no tape line for has no band, and the tile
says so ("LULD — no tape line held"; the backend's reason in the hover). A halt step draws nothing. Gappers and After
Hours draw no band, say nothing about one and ask for none (operator, 2026-10-27: "we dont need luld for gappers
and after hours cuz there are no luld lines"): bands run 09:30-16:00 ET, Gappers is the premarket board and After
Hours starts at 16:00. A tile that stays on screen across a list change stops asking when its list has no band.

**Its name in the desk's records.** The pop-up reports to the perf recorder (ADR 026) and the focus sensor
(ADR 033) as `window_id` `top-nine` (role `popout` in the desktop app, `browser` elsewhere), the key its bounds are
kept under. Until 2026-10-27 it reported as `main`: its 5 s report overwrote the desk's on `GET /api/perf/live`,
and the Electron focus report's `main` row could hand the desk the Top 9's minimized / focused state.

**Prefs (prefStore, `schema_version` 1).** `nova.topNine.list` (`gappers` | `gainers` | `afterhours`): the list on
screen; a grid button on the rail writes it before opening, and an open pop-up follows it (`storage` event), so a
second button switches the tab without reloading the window. Keep-on-top is the desktop app's (`nova:keepOnTop`, the
asking window only); a browser shows it locked with its reason.
