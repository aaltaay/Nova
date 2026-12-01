"""HOD Momo engine + integrity. Domain constants (Phase 3)."""
from constants_scanner import *  # noqa: F403

# ── HOD Momo Scanner ──────────────────────────────────────────────────────────

import os as _os

# Cache file keys / prefixes (kept in constants so cache.py and hod_momo.py share one source)
HOD_MOMO_ALERTS_PREFIX = "hod-momo"
HOD_MOMO_HIGHS_PREFIX = "hod-momo-highs"


def _hod_momo_cache_root() -> str:
    return (
        _os.environ.get("NOVA_CACHE_DIR")
        or _os.path.join(_os.path.dirname(__file__), ".cache")
    )


HOD_MOMO_CONFIG_FILE = _os.path.join(_hod_momo_cache_root(), "hod-momo-config.json")
HOD_MOMO_BLOCKLIST_FILE = _os.path.join(_hod_momo_cache_root(), "hod-momo-blocklist.json")

# Engine timing
# Anti-spam mute removed (2026-07-17): a 60s mute ≥ burst window starved the
# momentum "(N in Xs)" badge. Burst/consolidation alone rate-limits emits.
HOD_MOMO_COOLDOWN_SEC = 0.0          # 0 = mute off; do not raise without revisiting burst
HOD_MOMO_CONSOLIDATION_SEC = 10.0    # batch same-ticker alerts (momentum "N in Xs")
# A burst's first trigger is sent at the next flush tick; only the repeats inside the
# window wait for its end. Holding the first 10 s showed PFAI's 2026-10-13 first alert
# after the $5.94 top it was raised under. The tick bounds that first alert's wait.
HOD_MOMO_FLUSH_TICK_SEC = 0.25
# One desk's socket gets this long to take a /ws/hod-momo frame (and, after that,
# to take its close). A desk that stopped reading without closing held the feed's
# lock for every desk until its socket errored (#1264). Past it the desk is dropped
# and its socket closed with this code, so it reconnects and gets the whole list.
HOD_MOMO_DESK_SEND_TIMEOUT_SEC = 2.0
HOD_MOMO_DESK_HUNG_CLOSE_CODE = 1013  # RFC 6455 "try again later"
# The decision journal (hod_momo_decision_journal): a line per change of a symbol's verdict,
# a file per session day, kept this many days. Bump the version when a line's shape changes.
HOD_MOMO_DECISION_JOURNAL_KEEP_DAYS = 10
HOD_MOMO_DECISION_JOURNAL_SCHEMA_VERSION = 1
# HOD truth: last must be within this of session high (abs $ or relative).
HOD_MOMO_HOD_EPSILON_ABS = 0.01
HOD_MOMO_HOD_EPSILON_PCT = 0.001     # 0.1%
# momentum strategy specification: HOD Momentum needs a *new* high-of-day (+ momentum), not
# every retest of an already-set high (that's Running Up). After an observed /
# tick-6 raise of the session high, allow requires_hod strategies this long
# while price stays near the high (KB: alert may confirm within ~1 minute).
HOD_MOMO_NEW_HOD_GRACE_SEC = 60.0
# Approaching HOD (strategy 13): fire once when price re-touches a *stale*
# session high after a genuine pullback. Re-arm only after price dips this
# fraction below the session high (scales across $0.50 and $6 names).
HOD_MOMO_REAPPROACH_RESET_PCT = 0.005  # 0.5%
# Raw observability — when True, strategy float/RVOL/price gates are skipped
# (master = data-ready; HOD still requires high_seeded for requires_hod strats).
HOD_RAW_MODE = _os.environ.get("HOD_RAW_MODE", "").strip().lower() in (
    "1", "true", "yes", "on",
)
# Persist at most this often — writing the full day list on every emit freezes the API.
HOD_MOMO_ALERT_SAVE_INTERVAL_SEC = 5.0
# A forced save (rollover, reconcile, clear, shutdown) waits at most this long for
# the writer thread's queued snapshots to land first (hod_momo_writer, #553).
HOD_MOMO_WRITER_DRAIN_TIMEOUT_SEC = 10.0
HOD_MOMO_UNIVERSE_INTERVAL_SEC = 300.0  # refresh cadence for broad (full-asset) mode
# Focus mode: Top Gainer/Gapper shortlist + IBKR volume seeds — not the
# full US tape. Broad mode subscribed ~6k IEX symbols → zero trades (empty tab).
# momentum scans the whole market; Nova approximates that by
# unioning Top % Gain/Lose with HOT_BY_VOLUME / TOP_VOLUME_RATE / MOST_ACTIVE.
HOD_MOMO_UNIVERSE_MODE_FOCUS = "focus"
HOD_MOMO_UNIVERSE_MODE_BROAD = "broad"
HOD_MOMO_UNIVERSE_MODE = HOD_MOMO_UNIVERSE_MODE_FOCUS
HOD_MOMO_FOCUS_REFRESH_SEC = 5.0     # how often to rebuild focus set from scanner caches
HOD_MOMO_ALPACA_SUBSCRIBE_CHUNK = 200  # max symbols per Alpaca WS subscribe message
HOD_MOMO_SESSION_RESET_HOUR_ET = 4   # reset session state at 4:00 AM ET
HOD_MOMO_SESSION_RESET_POLL_SEC = 30.0  # background rollover check cadence
HOD_MOMO_SEED_REFRESH_SEC = 30.0     # IBKR volume-scanner seed cadence
# Seed the rolling price buffer from *local* 1-min bars once per symbol
# (store filled by operator charts / warm prefetch -- HOD never calls
# reqHistoricalData). Session high prefers tick-6; observed-warmup covers
# names that arrive unseeded. Full-session store bars still beat a 15-bar
# surge tail for the high floor when they happen to be present.
HOD_MOMO_SURGE_SEED_TIMEFRAME = "1Min"
HOD_MOMO_SURGE_SEED_BARS = 15          # last ~15 minutes of 1-min OHLCV (surge buffer only)
# ~960 one-minute bars covers the full 04:00-20:00 ET extended session when
# the local store already has them (no IB fill from this path).
HOD_MOMO_FULL_SESSION_BAR_LIMIT = 1000
HOD_MOMO_SURGE_SEED_POLL_SEC = 1.0     # drain pending seed queue
# A seed that found no stored bars asks again every RETRY_SEC for RETRY_WINDOW_SEC: the setup
# scanner's IBKR history usually lands seconds later (median 3.4 s on 2026-10-13), and a seed
# marked done at once kept 181 names live-only all day, PFAI among them.
HOD_MOMO_SURGE_SEED_RETRY_SEC = 10.0
HOD_MOMO_SURGE_SEED_RETRY_WINDOW_SEC = 600.0
# If tick-6 never arrives, seed the HOD floor from max observed print after
# this many seconds of watching -- without opening the new-HOD alert window.
HOD_MOMO_OBSERVED_SEED_WARMUP_SEC = 60.0
# Integrity / fail-loud data-flow checks (invisible-bug detectors).
HOD_MOMO_INTEGRITY_TICK_STALE_SEC = 15.0       # no HOD ticks while universe non-empty → fail (RTH)
HOD_MOMO_INTEGRITY_TICK_WARN_SEC = 3.0         # soft warn before hard stale fail (RTH)
# Tick thresholds are tuned for liquid regular-hours tape. Premarket /
# afterhours prints arrive in bursts with multi-second gaps even on a fully
# healthy live feed, so the warn gate scales per session. The hard stale
# (fail) gate stays tight -- a genuinely dead feed is still caught fast.
HOD_MOMO_INTEGRITY_TICK_WARN_EXTENDED_SEC = 12.0  # warn for premarket/afterhours
HOD_MOMO_INTEGRITY_TICK_WARN_MODES = frozenset({"premarket", "afterhours"})
# Closed (and any future idle modes): no live tape, roster, or HOD buffers.
# Scanner empty-cache and HOD hist/surge/rvol checks reuse this set.
HOD_MOMO_INTEGRITY_TICK_IDLE_MODES = frozenset({"closed"})
HOD_MOMO_INTEGRITY_WARMUP_SEC = 90.0           # grace after process start before tick check fails
HOD_MOMO_INTEGRITY_SURGE_MIN_SPAN_SEC = 240.0  # buffer span for "ready" (4 of 5 min window)
HOD_MOMO_INTEGRITY_SURGE_READY_MIN_PCT = 40.0  # % of buffered symbols that must be ready
HOD_MOMO_INTEGRITY_POLL_SEC = 20.0             # background integrity logger cadence
HOD_MOMO_INTEGRITY_ENRICHED_MIN_PCT = 30.0     # snaps with rvol vs tracked snaps
SCANNER_INTEGRITY_CACHE_STALE_SEC = 120.0      # gappers/gainers/losers cache age → warn/fail
# Row-price honesty on a *live* table (ADR 008 admission is name-only, so a
# fresh roster legitimately shows price=null for a short while). Past the grace
# window a live table whose rows still have no price means its L1 is starved —
# that is what silently emptied Price/Change/Volume for half the Gainers roster
# on 2026-08-26 while every other scanner check reported pass.
SCANNER_ROW_PRICE_GRACE_SEC = 180.0            # after roster_ts before coverage is judged
SCANNER_ROW_PRICE_WARN_PCT = 95.0              # priced rows below this → warn
SCANNER_ROW_PRICE_FAIL_PCT = 80.0              # priced rows below this → fail
# Active evaluation set (capacity-bounded) — ADR 008: deterministic admission,
# no quotas. Former Momo first (guaranteed), then round-robin across ranked
# Gappers/Gainers/Afterhours (see hod_momo_active.build_active_set). Live SLO:
# quote/eval age p95 ≤2s, max ≤3s for every *active* symbol.
HOD_MOMO_ACTIVE_SET_CAPACITY = 40
# The reserved block, at most half the pool: today's hot list first (ADR 044), then Former Momo in what is
# left of it; live movers always get the rest.
HOD_MOMO_FORMER_MOMO_MAX_SLOTS = 20
# Reserved *inside* HOD_MOMO_ACTIVE_SET_CAPACITY (not on top of it) for
# freshly-admitted, still-unpriced (score=0.0) rows ranked by IB scan rank.
# Without this, a table whose priced rows already fill capacity never lets a
# brand-new name (e.g. a fresh gapper at IB rank 3) win an L1 slot -- it has
# no score yet, so round-robin never reaches it (2026-08-31 XAIR starvation).
HOD_MOMO_ACTIVE_DISCOVERY_SLOTS = 6
# A discovery slot yields to the next unpriced-by-rank candidate once held
# this long without ever producing a price (broken/illiquid contract) --
# otherwise one stuck name could squat a slot for the rest of the session.
HOD_MOMO_DISCOVERY_HOLD_SEC = 20.0
HOD_MOMO_ACTIVE_HOT_PER_TICK = 10              # priority symbols every 1Hz tick
# hod_momo_session_focus.py's sticky/alert-history priority is retired from
# the active-set build path (REQ-HOD-005) but the module + constant below
# are left intact — still covered by their own unit tests.
HOD_MOMO_ACTIVE_SESSION_FOCUS_SLOTS = 8
HOD_MOMO_SESSION_FOCUS_MAX = HOD_MOMO_ACTIVE_SESSION_FOCUS_SLOTS
# Quiet L1 symbols (unchanged last) never re-fire quote listeners — heartbeat
# refreshes note_quote/note_evaluation so active-set SLOs stay honest.
# Heartbeat must keep p95 quote/eval age ≤2s. A 1s loop + 1.5s stale gate
# samples at ~2.0–2.2s and false-fails the SLO; refresh sooner.
HOD_MOMO_ACTIVE_HEARTBEAT_SEC = 0.5
HOD_MOMO_ACTIVE_HEARTBEAT_STALE_SEC = 0.75
# Quiet-tape strategy re-eval removed (2026-07-17): re-calling on_trade_update
# on a flat last amplified cold-start false HOD. Keep constant for tests/docs.
HOD_MOMO_ACTIVE_REEVAL_SEC = 5.0
HOD_MOMO_QUIET_REEVAL_ENABLED = False
# When integrity is failing, suppress new alert emits (banner stays loud).
HOD_MOMO_SUPPRESS_ALERTS_ON_INTEGRITY_FAIL = True
HOD_MOMO_INTEGRITY_ACTIVE_QUOTE_P95_SEC = 2.0
HOD_MOMO_INTEGRITY_ACTIVE_QUOTE_MAX_SEC = 3.0
HOD_MOMO_INTEGRITY_ACTIVE_EVAL_P95_SEC = 2.0
HOD_MOMO_INTEGRITY_ACTIVE_EVAL_MAX_SEC = 3.0
# Coverage <100% on a single newly-admitted explore name (39/40→98%) must not
# hard-fail the whole feed — quote/eval age gates catch real multi-symbol death.
# Below this floor (e.g. overnight 85%) still fails.
HOD_MOMO_INTEGRITY_ACTIVE_COVERAGE_FAIL_PCT = 90.0
# IBKR qualify/reqMktData failures (e.g. FRE as SMART USD) — skip from active
# set for this cooldown so explore does not permanently poison coverage.
HOD_MOMO_L1_SUBSCRIBE_FAIL_COOLDOWN_SEC = 300.0
HOD_MOMO_INTEGRITY_DISCOVERY_TO_EVAL_TARGET_SEC = 5.0
HOD_MOMO_FORMER_MOMO_STRATEGY_ID = 1  # empty former_momo_list → never fire
# Manual-only watchlist default seed (REQ-HOD-006) — user edits from here.
HOD_MOMO_FORMER_MOMO_DEFAULT_LIST = ["SPRC"]
HOD_MOMO_RUNNING_UP_STRATEGY_ID = 12  # momentum Running Up — no HOD required
HOD_MOMO_APPROACH_STRATEGY_ID = 13  # Re-touch of stale session high after pullback
HOD_MOMO_STRATEGY_ID_MAX = 13
# Squeeze family — session-focus sticky L1 when these are evaluated (not every tick).
HOD_MOMO_SESSION_FOCUS_STRATEGY_IDS = frozenset({2, 10, 11})

# Enrichment loop intervals
HOD_MOMO_ENRICH_INTERVAL_SEC = 30.0          # batch snapshot enrichment cadence
# discovery=ibkr: the most one enrichment pass spends snapshotting the names with no live Level 1 line,
# under IBKR_DISCOVERY_BRIDGE_TIMEOUT_SEC (25) so the bridge never cancels it and loses what answered.
# Off hours IBKR takes up to ~11 s per 5-symbol snapshot; 40 names timed out at 25 s every pass (#891).
HOD_MOMO_ENRICH_SNAPSHOT_BUDGET_SEC = 18.0
# ...and at most this many of those names per pass, the longest since their last try first, so a name
# IBKR never answers cannot hold the same place in front of the rest every pass.
HOD_MOMO_ENRICH_SNAPSHOT_MAX = 10
HOD_MOMO_FUNDAMENTALS_QUEUE_INTERVAL_SEC = 2.0  # fundamentals per-symbol drain cadence
HOD_MOMO_FUNDAMENTALS_BATCH_SIZE = 10            # symbols per fundamentals tick (warm up faster)
# mark_needs_fundamentals() only fires once (when float/52wk-high are unknown), so
# avg_volume/float/52wk-high are otherwise "fetch once, cache forever" for the life
# of the process. A multi-session runner (Former Momo list) whose fundamentals were
# first fetched days ago keeps an ancient avg_volume denominator while today's
# cumulative volume grows — pace RVOL explodes into the hundreds/thousands for that
# symbol while a same-day-flagged runner (fresh fetch) looks normal. The active
# heartbeat re-queues fundamentals for every active symbol on this cadence so
# avg_volume tracks yfinance's live (rolling) average instead of freezing at the
# first-ever fetch.
#
# Shorter than FUNDAMENTALS_CACHE_TTL (900s) on purpose: yfinance's own
# ``averageVolume`` visibly drifts within minutes for a symbol having an
# explosive-volume day (live-observed: a fresh fetch returned 3.3M shares for
# ATPC ~11 min after the process-start fetch had cached 13.6k — a 248x swing
# from Yahoo-side data alone, not from a bug in our fetch code). A 900s
# heartbeat cadence leaves a single bad/early read frozen for a full 15
# minutes; 300s gives ~3 chances per FUNDAMENTALS_CACHE_TTL window to catch up
# with a fast-drifting name while staying far under yfinance's practical
# throughput (40 active symbols / 10-per-tick batches easily drain in <10s).
HOD_MOMO_FUNDAMENTALS_REFRESH_SEC = 300.0

# Master gate defaults.
# momentum HOD Momo = new HOD + *per-strategy* momentum (float/RVOL/surge bands).
# Master surge is OFF by default so Medium Float / Low Float Rel Vol strategies
# are not double-gated by a global 3%/5min filter that momentum does not apply.
HOD_MOMO_MASTER_HOD_REQUIRED = True
HOD_MOMO_MASTER_SURGE_PCT = 0.0      # 0 = disabled; squeeze strategies keep their own surge
HOD_MOMO_MASTER_SURGE_WINDOW_MIN = 5  # minutes (used only when surge_pct > 0)
# Master RVOL retired (2026-07-17): master = data-ready (+ optional master surge).
# Per-strategy ``min_rvol`` is the RVOL gate (Float RelVol etc.). Soft bypass gone.
# Tradeable floor (operator, 2026-09-22): "I need to see things I can trade." A
# symbol on a roster with 13k shares traded and RVOL 0.19 (MI) still reached the
# board on "Approaching HOD". Momentum scanners gate on volume first (a high-of-day
# alert without volume and momentum together is noise): below these
# floors nothing fires, whatever the strategy. Unknown volume is not ready.
# Unknown RVOL passes the RVOL floor (the volume floor still holds); a known
# RVOL under it does not. Per-strategy ``min_rvol`` stays the setup threshold.
HOD_MOMO_MASTER_MIN_VOLUME = 100_000   # shares traded today, from the L1 quote
HOD_MOMO_MASTER_MIN_PRICE = 1.0        # dollars
HOD_MOMO_MASTER_MIN_RVOL = 1.5         # relative volume floor; 0 = off
HOD_MOMO_MASTER_PREMARKET_MIN_RVOL = 0.0   # session overrides retired -- strategy-level only
HOD_MOMO_MASTER_AFTERHOURS_MIN_RVOL = 0.0

# Pace RVOL (momentum "Relative Volume (Daily Rate)"): today_vol / (avg * expected share of
# the day's volume by now), the share read off RVOL_VOLUME_CURVE_CUM_FRAC below.
# Floor -- avoids insane RVOL in the first minutes after 04:00.
HOD_MOMO_RVOL_PACE_FLOOR = 0.02
HOD_MOMO_RVOL_USE_PACE = True
# momentum "Relative Volume (5 min %)": last-5m vol ÷ (avg_daily / bars_in_session).
# Session = 04:00–16:00 ET (720 min → 144 five-minute bars), the flat fallback.
HOD_MOMO_RVOL_5MIN_WINDOW_SEC = 300
HOD_MOMO_RVOL_5MIN_SESSION_MINUTES = 720.0
# When True, typical 5-min volume uses the time-of-day curve below (open/close heavy).
HOD_MOMO_RVOL_5MIN_USE_TOD = True
# Cumulative share of a stock-day's 04:00-20:00 volume traded by each ET minute-of-day
# (midnight=0), interpolated between knots. Measured 2026-10-13 from the Massive minute
# bars: 492 ordinary stock-days of 93 small caps ($1-$20, Gappers 2026-06/09, read on
# ordinary later days, spike days > 3x the stock's median left out), volume-weighted.
# It replaced a straight line over 04:00-16:00 that expected 36% of the day by 08:20
# (measured: 10%), so a premarket mover read ~3.5x too little RVOL and the tradeable
# floor held PFAI's 2026-10-13 breakout back until it had traded 275k shares.
RVOL_VOLUME_CURVE_CUM_FRAC: tuple[tuple[int, float], ...] = (
    (4 * 60, 0.000),        # 04:00 premarket open
    (4 * 60 + 30, 0.027),
    (6 * 60, 0.044),
    (7 * 60, 0.054),
    (8 * 60, 0.081),
    (8 * 60 + 30, 0.109),
    (9 * 60, 0.123),
    (9 * 60 + 30, 0.139),   # 09:30 RTH open
    (10 * 60, 0.286),       # the open's first half hour
    (11 * 60, 0.441),
    (12 * 60, 0.543),
    (14 * 60, 0.701),
    (15 * 60, 0.786),
    (16 * 60, 0.949),       # RTH close
    (18 * 60, 0.979),
    (20 * 60, 1.000),       # 20:00 AH end
)
HOD_MOMO_RVOL_5MIN_TOD_CUM_FRAC = RVOL_VOLUME_CURVE_CUM_FRAC

# RVOL fallback: when on IEX free tier, Alpaca historical bars are mostly empty.
# During warmup (first N seconds after startup), skip the RVOL master gate entirely
# so the scanner can fire while yfinance data loads progressively.
HOD_MOMO_RVOL_WARMUP_GRACE_SEC = 300            # 5 min: skip RVOL gate while yfinance warms up
# Bump when master/strategy defaults change so persisted configs migrate once.
HOD_MOMO_CONFIG_SCHEMA_VERSION = 10  # v10: tradeable floor -- a persisted min_rvol of 0 becomes the floor once

# Strategy names (canonical order 1–13)
HOD_MOMO_STRATEGY_NAMES: dict[int, str] = {
    1:  "Former Momo Stock",
    2:  "Squeeze Alert - 52wk Breakout",
    3:  "Low Float - Med Rel Vol",
    4:  "Low Float - High Rel Vol - Price $20+",
    5:  "Low Float Volatility Hunter",
    6:  "Medium Float - High Rel Vol - Price under $20",
    7:  "Low Float - High Rel Vol",
    8:  "Medium Float - High Rel Vol - Price $20+",
    9:  "Medium Float - Med Rel Vol - Price $20+",
    10: "Squeeze Alert - Up 10% in 10min",
    11: "Squeeze Alert - Up 5% in 5min",
    12: "Running Up Alert",
    13: "Approaching HOD",
}

# Strategy default colors (hex)
HOD_MOMO_STRATEGY_COLORS: dict[int, str] = {
    1:  "#FF9100",
    2:  "#FFD600",
    3:  "#66BB6A",
    4:  "#00BFA5",
    5:  "#FF5252",
    6:  "#B388FF",
    7:  "#00E676",
    8:  "#448AFF",
    9:  "#78909C",
    10: "#00E5FF",
    11: "#40C4FF",
    12: "#FF6E40",
    13: "#FFC107",
}

# Audio ON by default for all except Former Momo (1) and Medium Float $20+ (8, 9)
HOD_MOMO_STRATEGY_AUDIO_DEFAULT: dict[int, bool] = {
    1: False, 2: True, 3: True, 4: True, 5: True,
    6: True, 7: True, 8: False, 9: False, 10: True, 11: True, 12: True,
    13: True,
}

# Per-strategy default config values.
# Keys match StrategyConfig field names. Missing keys use the universal 0-disabled default.
HOD_MOMO_STRATEGY_DEFAULTS: dict[int, dict] = {
    1: {  # Former Momo Stock — off until we have a real momentum fill path
        "enabled": False,
        "min_rvol": 2.0,
        "former_momo_list": HOD_MOMO_FORMER_MOMO_DEFAULT_LIST,
    },
    2: {  # Squeeze Alert - 52wk Breakout
        "proximity_52wk_pct": 1.0,
        "min_rvol": 1.5,
        "surge_pct": 3.0,
        "surge_window_min": 5,
    },
    3: {  # Low Float - Med Rel Vol
        "max_float": 10_000_000,
        "min_rvol": 2.0,
        "max_rvol": 4.9,
    },
    4: {  # Low Float - High Rel Vol - Price $20+
        "max_float": 10_000_000,
        "min_rvol": 5.0,
        "min_price": 20.0,
    },
    5: {  # Low Float Volatility Hunter
        "max_float": 10_000_000,
        "min_rvol": 3.0,
        "min_change_pct": 5.0,
    },
    6: {  # Medium Float - High Rel Vol - Price under $20
        "min_float": 10_000_000,
        "max_float": 50_000_000,
        "min_rvol": 5.0,
        "max_price": 19.99,
    },
    7: {  # Low Float - High Rel Vol
        "max_float": 10_000_000,
        "min_rvol": 5.0,
    },
    8: {  # Medium Float - High Rel Vol - Price $20+
        "min_float": 10_000_000,
        "max_float": 50_000_000,
        "min_rvol": 5.0,
        "min_price": 20.0,
    },
    9: {  # Medium Float - Med Rel Vol - Price $20+
        "min_float": 10_000_000,
        "max_float": 50_000_000,
        "min_rvol": 2.0,
        "max_rvol": 4.9,
        "min_price": 20.0,
    },
    10: {  # Squeeze Alert - Up 10% in 10min — momentum HOD widget requires new HOD
        "surge_pct": 10.0,
        "surge_window_min": 10,
        "requires_hod": True,
    },
    11: {  # Squeeze Alert - Up 5% in 5min — momentum HOD widget requires new HOD
        "surge_pct": 5.0,
        "surge_window_min": 5,
        "requires_hod": True,
    },
    12: {  # Running Up Alert — momentum separate scanner; momentum without HOD
        "requires_hod": False,
        "surge_pct": 5.0,
        "surge_window_min": 5,
        "min_rvol": 2.0,
    },
    13: {  # Approaching HOD — re-touch of stale session high after pullback
        "requires_hod": False,  # custom latch path in hod_momo_approach / trade
        "enabled": True,
    },
}

# ── Desktop (Electron) local API ──────────────────────────────────────────────
# Sidecar binds here; Electron UI always talks to this loopback address.

# ── QA pass two (2026-09-22): Scanner / header / layout batch ────────────────
# Alerts raised before QA C33's fix stored ``change_pct = snap.change_pct or
# 0.0``, so a snapshot with no change read "CHG 0.0%". An exact 0.0 on an
# alert created before this instant (2026-09-23 00:00 ET, when every desk runs
# the fix) is that fill-in and is restored as unknown. Later alerts are read
# as stored.
HOD_MOMO_INVENTED_CHANGE_BEFORE_TS = 1_790_136_000

# ── A rebuilt day's HOD Momo alerts (ADR 023 amendment 2026-10-14) ────────────
# The real engine replayed over a Massive-rebuilt Sim day: the active set chosen from
# each minute's rebuilt boards, fed L1-like ticks made from the day's trades.
# Shapes: architecture/schema/scanner.md, "A rebuilt day's HOD Momo alerts".
HOD_MOMO_REBUILD_SUBDIR = "hod_momo"                 # under the leaderboard root
HOD_MOMO_REBUILD_SCHEMA_VERSION = 1                  # the data and job files
# Bumped when the rebuild's own logic changes, so a day built by older code is built again.
# 2 (2026-10-20): the float is SEC shares outstanding filed before the day, not Yahoo's float now.
# 3 (2026-10-24): the day's volume leaves out the auction repeat records (conditions 15 / 16 / 38, #1220, #1219).
HOD_MOMO_REBUILD_LOGIC_VERSION = 3
HOD_MOMO_REBUILD_JOB_KEY = "hod_momo"                # the job file's board name
# IBKR's L1 stream conflates a stock's prints to one last-price tick per interval.
HOD_MOMO_REBUILD_L1_TICK_SEC = 0.25
# Rows of the live Gainers scan (IBKR_SCAN_MAX_ROWS): a rebuilt `market` board holds 100.
HOD_MOMO_REBUILD_GAINER_ROWS = 50
# yfinance's averageVolume is a 3-month average; fiftyTwoWeekHigh spans 52 weeks.
HOD_MOMO_REBUILD_AVG_VOLUME_SESSIONS = 63
HOD_MOMO_REBUILD_52WK_SESSIONS = 252
# How far back day-bar files are looked for, in calendar days (252 sessions plus holidays).
HOD_MOMO_REBUILD_DAILY_LOOKBACK_DAYS = 380
HOD_MOMO_REBUILD_PROGRESS_EVERY_SEC = 1.0
HOD_MOMO_REBUILD_STALE_SEC = 60.0                    # a building job nobody rewrote this long died
HOD_MOMO_REBUILD_STOP_WAIT_SEC = 10.0
HOD_MOMO_REBUILD_FINGERPRINT_TTL_SEC = 30.0
# What the float on a rebuilt alert is: SEC shares outstanding filed by the calendar day before, on the day's
# share basis -- an upper bound on the float, never a later number (day_movers.floats.sec_shares, before=True).
HOD_MOMO_REBUILD_FLOAT_BASIS = "sec_outstanding_prior_day"
# Many rebuilt days in a row (hod_momo_rebuild.batch): its folder under the HOD rebuild folder, the file that
# stops it starting another day, and how often it looks at its running days.
HOD_MOMO_REBUILD_BATCH_SUBDIR = "batch"
HOD_MOMO_REBUILD_BATCH_STOP_FILE = "STOP"
HOD_MOMO_REBUILD_BATCH_POLL_SEC = 2.0
