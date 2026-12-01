"""Tunables for the offline leaderboard rebuild (ADR 023) -- research only.

Nothing here is imported by backend/. The row vocabulary, the ranking presets and
the store live in ``backend/leaderboard`` and ``backend/constants_leaderboard.py``;
this file holds only what the rebuild itself decides.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
_CATALYSTS_DIR = REPO_ROOT / "research" / "catalysts"
if str(_CATALYSTS_DIR) not in sys.path:
    sys.path.append(str(_CATALYSTS_DIR))   # last: only cat_config is wanted from there, nothing it could shadow
from cat_config import checkouts  # noqa: E402  (this checkout, then the main one from a worktree)


def archive_db(repo: Path = REPO_ROOT) -> Path:
    """Nova's ``archive.db`` (#1068): ``NOVA_ARCHIVE_DB``, else the one in ``NOVA_CACHE_DIR`` (the desk's cache
    folder, alone when set), else the main checkout's -- the desk's -- then, from a linked worktree, the
    worktree's own, then ``F:\\Nova\\cache`` (where ``tools/data_root.py`` moves the cache); the first on disk,
    else the main checkout's. The main checkout's comes first because a backend started in a worktree leaves an
    empty archive there. The same folders, in the same order, as ``research/market_reads/roots.py`` (#1265)."""
    from constants_archive_news import ARCHIVE_DB_FILENAME
    from constants_data_root import DATA_CACHE_TARGET_WIN
    explicit = os.environ.get("NOVA_ARCHIVE_DB")
    if explicit:
        return Path(explicit)
    if os.environ.get("NOVA_CACHE_DIR"):
        return Path(os.environ["NOVA_CACHE_DIR"]) / ARCHIVE_DB_FILENAME
    folders = [root / "backend" / ".cache" for root in reversed(checkouts(repo))] + [Path(DATA_CACHE_TARGET_WIN)]
    candidates = [folder / ARCHIVE_DB_FILENAME for folder in folders]
    return next((path for path in candidates if path.is_file()), candidates[0])


# ── Inputs ──────────────────────────────────────────────────────────────────
# Massive flat files (same env override as research/orb/common.py).
DATA_ROOT = Path(os.environ.get("NOVA_MARKET_DATA_DIR") or r"E:\Nova\massive")
MINUTE_SUBDIR = "minute_aggs_v1"
DAY_SUBDIR = "day_aggs_v1"
REFERENCE_SUBDIR = Path("store") / "reference"
RESEARCH_DB = DATA_ROOT / "store" / "orb.duckdb"
# Nova's own enrichment snapshots (float as known that day, 2026-07-28 onward).
# Opened read-only; the main checkout's archive, not a worktree's (``archive_db``).
ARCHIVE_DB = archive_db()

TZ_NAME = "America/New_York"
# One row per ticker per minute; volume is fractional from 2026 on, so DOUBLE.
CSV_COLUMNS = (
    "{'ticker': 'VARCHAR', 'volume': 'DOUBLE', 'open': 'DOUBLE', 'close': 'DOUBLE',"
    " 'high': 'DOUBLE', 'low': 'DOUBLE', 'window_start': 'BIGINT', 'transactions': 'BIGINT'}"
)
DUCKDB_THREADS = 8
DUCKDB_MEMORY_LIMIT = "3GB"

# ── The session grid ────────────────────────────────────────────────────────
SESSION_START_MIN_ET = 4 * 60          # 04:00 ET, the first bar's window
SESSION_MINUTES = 16 * 60              # 04:00-20:00 ET: bar windows j = 0..959
# Board boundaries k = 1..960 -> minute_ts 04:01..20:00 ET; bar j is used at k iff j + 1 <= k.
REGULAR_OPEN_J = 9 * 60 + 30 - SESSION_START_MIN_ET   # the 09:30 bar
# The 09:30 boundary (bars closed by 09:30: premarket only). The live Gappers list freezes
# at 09:30 ET, so the rebuilt Gappers take their membership and order from this board.
GAPPERS_FREEZE_K = REGULAR_OPEN_J
PRIOR_CLOSE_HOUR_ET = 16               # news counts from the prior session's 16:00 ET close
# The After Hours board (2026-10-12): the 16:00 bar (j 720) is the first after-hours bar -- the minute
# files carry no closing cross -- and it has closed by the 16:01 boundary, when the day's official close
# (the day_aggs file of the session itself) is known. Nothing earlier reads that file.
REGULAR_CLOSE_J = 16 * 60 - SESSION_START_MIN_ET
AFTERHOURS_FIRST_K = REGULAR_CLOSE_J + 1
# IBKR's TOP_AFTER_HOURS_PERC_GAIN scan answers this many rows: the after-hours gainers, by the move
# since the regular close, before the live list's own filter and order (ranking.AFTERHOURS_RULES).
AFTERHOURS_SCAN_ROWS = 50

# ── Universe ────────────────────────────────────────────────────────────────
# Reference ``type``: common stock and ADR common. A ticker missing from the
# reference, or with no type there, is left out (counted in the build log).
UNIVERSE_TYPES = ("CS", "ADRC")
# Reference MIC -> the desk's exchange vocabulary (backend/exchanges.py _KNOWN_EXCHANGES).
MIC_TO_EXCHANGE = {"XNAS": "NASDAQ", "XNYS": "NYSE", "XASE": "AMEX", "ARCX": "ARCA", "BATS": "BATS"}

# ── Time-of-day RVOL (rvol_basis "time_of_day_20") ──────────────────────────
RVOL_LOOKBACK_SESSIONS = 20
# Fewer prior sessions in which the symbol printed than this -> rvol unknown.
RVOL_MIN_PRIOR_SESSIONS = 10

# ── Splits confirmed from SEC filings (#772; AGENTS.md section 3) ──────────
# Massive's split list misses some splits; confirm_splits.py adds the ones an SEC filing
# proves, beside the leaderboard store, and lb_io.load_splits reads them back.
LEADERBOARD_DIR = Path(os.environ.get("NOVA_LEADERBOARD_DIR") or r"F:\Nova\leaderboard")
CONFIRMED_SPLITS_PATH = LEADERBOARD_DIR / "splits_confirmed.json"
CONFIRMED_SPLITS_SCHEMA_VERSION = 1
# A filing's text never changes; the suffix names how it was read, so a new reader re-reads.
SPLIT_FILING_CACHE_DIR = LEADERBOARD_DIR / "split_filings"
SPLIT_FILING_CACHE_SUFFIX = ".v1.txt"
# Suspects: an overnight open at least / at most this multiple of the prior close, nothing listed.
SPLIT_SUSPECT_UP = 1.8
SPLIT_SUSPECT_DOWN = 0.7
# The filings looked at: 8-K / 8-K/A with Item 5.03 or 3.03, or any 6-K / 6-K/A, filed in this window.
SPLIT_FILING_DAYS_BEFORE = 60
SPLIT_FILING_DAYS_AFTER = 3
SPLIT_8K_FORMS = ("8-K", "8-K/A")
SPLIT_8K_ITEMS = ("5.03", "3.03")
SPLIT_6K_FORMS = ("6-K", "6-K/A")
# The split-adjusted open over the prior close must sit in this band; tighter when the
# filing names no effective date.
SPLIT_ADJUSTED_BAND = (0.5, 2.0)
SPLIT_ADJUSTED_BAND_NO_DATE = (0.67, 1.5)
# Massive lists a split for the ticker this close: reported, never added (it would adjust twice).
SPLIT_LISTED_NEARBY_SESSIONS = 10
# Exhibits read when the primary document does not state the split.
SPLIT_MAX_EXHIBITS = 3

# ── Output ──────────────────────────────────────────────────────────────────
TOP_N_DEFAULT = 100
WRITE_CHUNK_MINUTES = 60

# --- Unattended five-year rebuild (build_leaderboard.py --all) ---
# A complete rebuilt session covers every minute boundary 04:01-20:00 ET.
EXPECTED_MINUTES = 960
# ... per board: After Hours covers 16:01-20:00 (240 boundaries).
REBUILT_BOARD_MINUTES = {"market": EXPECTED_MINUTES, "losers": EXPECTED_MINUTES, "gappers": EXPECTED_MINUTES,
                         "afterhours": SESSION_MINUTES - REGULAR_CLOSE_J}
# Sessions per reference / news load: bounds memory over five years.
CHUNK_DAYS_DEFAULT = 20
# --avoid-session: never build 03:45-20:05 ET on a weekday -- the live recorder
# writes the same store 04:00-20:00 and the desk needs the machine.
AVOID_FROM_MIN_ET = 3 * 60 + 45
AVOID_UNTIL_MIN_ET = 20 * 60 + 5
