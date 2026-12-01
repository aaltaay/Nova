"""The daily loss limit's constants (ADR 056, ADR 063, ADR 072; ``architecture/schema/loss-limit.md``)."""
from __future__ import annotations

LOSS_LIMIT_FILE = "loss-limit.json"                 # the operator's setting, in the operator cache
LOSS_LIMIT_STATE_FILE = "loss-limit-state.json"     # today's warnings and trips per account and line
# ADR 072: version 3 holds the four lines. Version 1 (one line) reads as the Account line; version 2's Bots line
# is dropped and Claude's and the brain's lines start at their default.
LOSS_LIMIT_SCHEMA_VERSION = 3
LOSS_LIMIT_STATE_SCHEMA_VERSION = 3                 # version 1's record per account is its Account line; 2's ``bots`` is dropped

LOSS_LIMIT_DEFAULT_USD = 2000                       # whole dollars
LOSS_LIMIT_TRADER_DEFAULT_USD = 500                 # Claude's and the brain's line until you set it (ADR 072 decision 7)
LOSS_LIMIT_MIN_USD = 10
LOSS_LIMIT_MAX_USD = 1_000_000
LOSS_LIMIT_DEFAULT_WARN = True
LOSS_LIMIT_DEFAULT_NO_NEW_BUYS = True
LOSS_LIMIT_DEFAULT_AUTO_SELL = False

LOSS_LIMIT_WARN_FRACTION = 0.8                      # Warn me speaks at 80% of the limit
LOSS_LIMIT_CONFIRM_SEC = 10.0                       # the loss stays past a line this long before anything happens
LOSS_LIMIT_POLL_SEC = 1.0
LOSS_LIMIT_SELL_RETRIES = 3

LOSS_LIMIT_ACCOUNTS = ("live", "paper", "sim")

# The lines (ADR 072 decision 8): the Account line counts every trade opened today; You, Claude and the brain each
# count their own. A trade belongs to whoever's order opened its shares (``owners.whose``). The same words as the
# traders' books (``constants_owners.OWNERS``).
LOSS_LIMIT_LINE_ACCOUNT = "account"
LOSS_LIMIT_LINE_YOU = "you"
LOSS_LIMIT_LINE_CLAUDE = "claude"
LOSS_LIMIT_LINE_BRAIN = "brain"
LOSS_LIMIT_TRADER_LINES = (LOSS_LIMIT_LINE_CLAUDE, LOSS_LIMIT_LINE_BRAIN)   # each is its trader's day stop
LOSS_LIMIT_SIDES = (LOSS_LIMIT_LINE_YOU, *LOSS_LIMIT_TRADER_LINES)
LOSS_LIMIT_LINES = (LOSS_LIMIT_LINE_ACCOUNT, *LOSS_LIMIT_SIDES)
# Earlier bots' fills (the retired bots', ADR 072 decision 2) count on the Account line only: a book, not a line.
LOSS_LIMIT_BOOK_EARLIER_BOTS = "earlier_bots"
LOSS_LIMIT_BOOKS = (*LOSS_LIMIT_SIDES, LOSS_LIMIT_BOOK_EARLIER_BOTS)      # ``stocks[].by`` on the wire, in this order
# Each line's dollars in the setting; null for a side line is no line (the Account line is always set).
LOSS_LIMIT_LINE_KEYS = {LOSS_LIMIT_LINE_ACCOUNT: "limit_usd", LOSS_LIMIT_LINE_YOU: "you_usd",
                        LOSS_LIMIT_LINE_CLAUDE: "claude_usd", LOSS_LIMIT_LINE_BRAIN: "brain_usd"}
LOSS_LIMIT_RETIRED_BOTS_KEY = "bots_usd"            # version 2's Bots line: dropped on read, refused on save

LOSS_LIMIT_ORIGIN = "loss_limit"                    # the origin on the Account line's Auto sell
# The origin on a side line's Auto sell: the close is stamped with the line that sold, so the count gives
# its shares back to that side, and the Orders table says which line sold.
LOSS_LIMIT_SIDE_ORIGINS = {LOSS_LIMIT_LINE_YOU: "loss_limit_you", LOSS_LIMIT_LINE_CLAUDE: "loss_limit_claude",
                           LOSS_LIMIT_LINE_BRAIN: "loss_limit_brain"}
LOSS_LIMIT_ORIGINS = (LOSS_LIMIT_ORIGIN, *LOSS_LIMIT_SIDE_ORIGINS.values())
# The one account Claude and the brain open trades on (``constants_traders.TRADER_VENUE``): a trader's line there
# is its day stop.
LOSS_LIMIT_TRADER_ACCOUNT = "paper"

# Reason codes on the wire.
LOSS_LIMIT_REASON_NO_NEW_BUYS = "LOSS_LIMIT_NO_NEW_BUYS"
LOSS_LIMIT_REASON_INVALID = "LOSS_LIMIT_INVALID"
