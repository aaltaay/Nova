"""What the daily loss limit counts: trades opened today, nothing held before, and whose (ADR 056, ADR 063, ADR 072). Pure.

Per stock with fills today: the cash those fills moved (a buy pays, a sell receives), less their
commissions and fees, plus the shares still held at the account's own mark. A stock the account
already held when the day began (its shares now less today's net is not zero) never counts,
however it was traded today. An open position with no usable mark makes the whole figure
unknown: a stated unknown, never a guess. An unknown commission is counted as unknown in words
but the rest still counts -- a commission only ever adds to a loss.

**Whose trade (ADR 072).** A trade belongs to whoever's order opened its shares. ``Fill.by`` is the holder
that sent the fill -- ``you``, ``claude``, ``brain``, a retired bot by its origin, or ``bots`` for a close of
every holder but you -- read from the order's own stamps by ``loss_limit.accounts``
(``owners.whose.holder_of``), or None for one of Nova's own closes (KILL, the day cover, a margin call, the
Account line's Auto sell). A stock's fills are read in the order they filled, and each splits across the
stock's holders by the books' own rule (``owners.split.split_fill``): it first closes shares held the other
way -- its sender's own first; Nova's own close takes from each side in proportion to what it holds -- and
what is left opens for its sender (Nova's own close never opens; if one did, it is yours). The cash a part
moves, and its share of the commission, go to the holder whose shares it closed or opened.

Each book's P&L -- yours, Claude's, the brain's and Earlier bots' (``LOSS_LIMIT_BOOKS``) -- is its holders'
cash plus their shares at the mark, and the books always add up to the account's. You, Claude and the brain
each have a line; Earlier bots' figure counts on the Account line only.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Iterable, Mapping

from constants_loss_limit import LOSS_LIMIT_BOOKS, LOSS_LIMIT_LINE_ACCOUNT, LOSS_LIMIT_LINE_YOU
from owners.split import split_fill as _split_fill  # the rule's one owner (ADR 069, ADR 072)
from owners.whose import book_of as _book_of

_EPS = 1e-6


@dataclass(frozen=True)
class Fill:
    symbol: str
    shares: float          # signed: + bought, - sold
    price: float
    cost: float | None     # commission and fees; None when the account has not said
    by: str | None = LOSS_LIMIT_LINE_YOU    # the holder that sent it; None: one of Nova's own closes
    ts: float = 0.0        # when it filled: a stock's fills are read in this order


@dataclass(frozen=True)
class Held:
    shares: float          # signed: + long, - short
    mark: float | None


@dataclass
class Count:
    pnl: float | None                      # today's trades' P&L, negative a loss; None when unknown
    unknown: str | None = None             # why ``pnl`` is None
    # [{symbol, pnl, shares, by: {you: {pnl, shares}, claude: {...}, brain: {...}, earlier_bots: {...}}}]
    stocks: list[dict] = field(default_factory=list)
    held_before: list[str] = field(default_factory=list)  # stocks held before today: never counted
    costs_unknown: int = 0                 # fills whose commission the account has not said
    sides: dict[str, float] = field(default_factory=dict)  # each book's P&L (``LOSS_LIMIT_BOOKS``)

    @property
    def loss(self) -> float | None:
        """The account's loss as a positive number (0 for a gain); None when unknown."""
        return self.loss_of(LOSS_LIMIT_LINE_ACCOUNT)

    def pnl_of(self, line: str) -> float | None:
        """``line``'s P&L: the account's, or one book's; None when unknown."""
        if self.pnl is None:
            return None
        return self.pnl if line == LOSS_LIMIT_LINE_ACCOUNT else float(self.sides.get(line, 0.0))

    def loss_of(self, line: str) -> float | None:
        pnl = self.pnl_of(line)
        return None if pnl is None else max(0.0, -pnl)

    def opened_today(self, line: str = LOSS_LIMIT_LINE_ACCOUNT) -> list[dict]:
        """What Auto sell may sell for ``line``, ``[{symbol, pnl, shares}]``: counted today and still held --
        every share for the Account line, only that book's for a side line."""
        out: list[dict] = []
        for stock in self.stocks:
            mine = stock if line == LOSS_LIMIT_LINE_ACCOUNT else (stock.get("by") or {}).get(line) or {}
            shares = float(mine.get("shares") or 0.0)
            if abs(shares) > _EPS:
                out.append({"symbol": stock["symbol"], "pnl": mine.get("pnl"), "shares": shares})
        return out


def _finite(value: float | None) -> bool:
    return value is not None and math.isfinite(value)


def _split(rows: list[Fill]) -> dict[str, dict[str, float]]:
    """``{holder: {cash, shares}}`` in one stock today: whoever opened the shares owns the trade."""
    own: dict[str, dict[str, float]] = {}
    for fill in sorted(rows, key=lambda f: f.ts):
        size = abs(fill.shares)
        if size <= _EPS:
            continue
        buy = fill.shares > 0
        sign = 1.0 if buy else -1.0
        held = {holder: lot["shares"] for holder, lot in own.items() if abs(lot["shares"]) > _EPS}
        for holder, shares, _closes in _split_fill(held, size, buy, fill.by):
            lot = own.setdefault(holder, {"cash": 0.0, "shares": 0.0})
            lot["shares"] += sign * shares
            lot["cash"] -= sign * shares * fill.price
            if fill.cost is not None:
                lot["cash"] -= fill.cost * shares / size
    return own


def _books(owned: dict[str, dict[str, float]], mark: float) -> tuple[dict[str, float], dict[str, float]]:
    """``({book: P&L at the mark}, {book: shares})`` from one stock's holders; only the books that traded it."""
    pnl: dict[str, float] = {}
    shares: dict[str, float] = {}
    for holder, lot in owned.items():
        book = _book_of(holder) or LOSS_LIMIT_LINE_YOU
        pnl[book] = pnl.get(book, 0.0) + lot["cash"] + lot["shares"] * mark
        shares[book] = shares.get(book, 0.0) + lot["shares"]
    return pnl, shares


def count(fills: Iterable[Fill], held: Mapping[str, Held]) -> Count:
    by_symbol: dict[str, list[Fill]] = {}
    for fill in fills:
        by_symbol.setdefault(fill.symbol.upper(), []).append(fill)
    out = Count(pnl=0.0)
    total = 0.0
    books: dict[str, float] = {}
    for symbol in sorted(by_symbol):
        rows = by_symbol[symbol]
        now = held.get(symbol)
        shares_now = float(now.shares) if now is not None else 0.0
        net_today = sum(f.shares for f in rows)
        if abs(shares_now - net_today) > _EPS:
            out.held_before.append(symbol)
            continue
        cash = 0.0
        for fill in rows:
            cash -= fill.shares * fill.price
            if fill.cost is None:
                out.costs_unknown += 1
            else:
                cash -= fill.cost
        mark = 0.0
        if abs(shares_now) > _EPS:
            mark = now.mark if now is not None else None
            if not _finite(mark) or mark <= 0:
                return Count(pnl=None, unknown=f"{symbol} has no price to mark its open shares",
                             held_before=out.held_before, costs_unknown=out.costs_unknown)
            cash += shares_now * mark
        total += cash
        split, book_shares = _books(_split(rows), mark)
        for book, pnl in split.items():
            books[book] = books.get(book, 0.0) + pnl
        pnl_cents = _cents(round(cash, 2), split)
        by = {book: {"pnl": pnl_cents[book],
                     "shares": round(book_shares[book] if abs(book_shares.get(book, 0.0)) > _EPS else 0.0, 6)}
              for book in LOSS_LIMIT_BOOKS}
        out.stocks.append({"symbol": symbol, "pnl": round(cash, 2), "shares": shares_now, "by": by})
    out.pnl = round(total, 2)
    out.sides = _cents(out.pnl, books)
    return out


def _cents(whole: float, parts: dict[str, float]) -> dict[str, float]:
    """Every book's figure in cents, adding up to ``whole`` (already in cents): the last book that traded takes
    the rounding left over, so the books are always the Account figure, on each stock and in total (PR #1130
    review). A book that did not trade reads 0."""
    out = {book: 0.0 for book in LOSS_LIMIT_BOOKS}
    traded = [book for book in LOSS_LIMIT_BOOKS if book in parts]
    for book in traded[:-1]:
        out[book] = round(parts[book], 2) + 0.0
    if traded:
        out[traded[-1]] = round(whole - sum(out.values()), 2) + 0.0
    return out
