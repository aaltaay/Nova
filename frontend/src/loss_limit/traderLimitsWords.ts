/**
 * Settings > Loss limits, one column per trader (ADR 072 decision 7; approved mockup brain-switches v1, section 4):
 * the columns, the five rows, each row's hover tip, each box's rule, and how a box reads and is read. Pure.
 *
 * Claude's and the brain's boxes are their own setting (`claude_usd` / `brain_usd`, and `trader-limits.json`).
 * Your column shows your existing settings: your loss line, which is set here, and your order size limit on
 * Paper and Sim (ADR 064), which is shown here and set in its own box below. Budget and flat by are not yours.
 */
import type { AiTrader } from '../constantGroups/owners';
import type { LossLimitSideKey } from './lossLimitApi';
import type { TraderLimitKey } from './traderLimitsApi';

export type TraderColumn = 'you' | AiTrader;
export type TraderRow = 'loss' | TraderLimitKey;

export const TRADER_COLUMNS: readonly TraderColumn[] = ['you', 'claude', 'brain'];
export const TRADER_COLUMN_NAMES: Record<TraderColumn, string> = { you: 'You', claude: 'Claude', brain: 'The brain' };
/** Each column's loss line in the loss limit's setting. */
export const TRADER_LOSS_KEYS: Record<TraderColumn, LossLimitSideKey> = {
  you: 'you_usd', claude: 'claude_usd', brain: 'brain_usd',
};

export const TRADER_LIMITS_LABEL = 'Limits by trader';
/** What a box holds: dollars get a "$" before them, a time "ET" after it. */
export type TraderUnit = 'usd' | 'shares' | 'time';

export interface TraderRowWords {
  row: TraderRow;
  label: string;
  unit: TraderUnit;
  tip: string;
}

export const TRADER_ROWS: readonly TraderRowWords[] = [
  {
    row: 'loss', label: 'Daily loss limit', unit: 'usd',
    tip: "Each trader's own line, counted like the account's: only the trades it opened today. At your line, No " +
      "new buys stops only your buys and Auto sell sells only your shares. Claude's and the brain's line is its " +
      'day stop: at it that trader is done for today, with no new trade until 04:00 ET, and its open trade keeps ' +
      'its stop and target. Empty: no line.',
  },
  {
    row: 'max_shares', label: 'Max shares', unit: 'shares',
    tip: 'The most shares one order may buy; Claude and the brain are refused an order over theirs. Yours is your ' +
      'order size limit on Paper and Sim: set it in the box below.',
  },
  {
    row: 'risk_usd', label: 'Risk a trade', unit: 'usd',
    tip: 'The most one trade may lose at its stop: shares x the distance from the entry to the stop. Yours is your ' +
      "order size limit's Max risk at stop: set it in the box below.",
  },
  {
    row: 'budget_usd', label: 'Budget', unit: 'usd',
    tip: 'The most a trader may hold at once: its open shares at the price now, plus its orders waiting to buy. ' +
      "Your own trades use the account's buying power.",
  },
  {
    row: 'flat_by', label: 'Flat by', unit: 'time',
    tip: "Nova sells the trader's shares and cancels its orders at this time, New York time. Never later than " +
      '15:55: neither holds overnight. Your own trades are yours to close.',
  },
];

/** Your column where a row is not yours (the mockup's dashed boxes). */
export const TRADER_YOU_NO_LIMIT = 'no limit';
export const TRADER_YOU_BUDGET = 'the account';
export const TRADER_YOU_FLAT_BY = 'yours';
export const TRADER_YOU_SET_BELOW = 'Your order size limit on Paper and Sim. Set it in the Order size limit box below.';
export const TRADER_YOU_NOT_YOURS = 'Not yours: your own trades have none.';
export const TRADER_UNREAD = '…';
export const TRADER_TIME_ZONE = 'ET';

export const TRADER_LIMITS_BUSY_READING = "Reading Claude's and the brain's limits…";
export const TRADER_LIMITS_BUSY_SAVING = 'Saving the limit…';
export const TRADER_LIMITS_READ_FAILED = "Nova could not read Claude's and the brain's limits";
export const TRADER_LIMITS_SAVE_FAILED = 'The limit was not saved';

/** Each box's rule (`traders.md`, "The limits"), said when a typed value breaks it. */
export const TRADER_LIMIT_RULES: Record<TraderLimitKey, { min: number; max: number; said: string }> = {
  max_shares: { min: 1, max: 10_000, said: 'Whole shares, 1 to 10,000' },
  risk_usd: { min: 1, max: 10_000, said: 'Whole dollars, $1 to $10,000' },
  budget_usd: { min: 100, max: 1_000_000, said: 'Whole dollars, $100 to $1,000,000' },
  flat_by: { min: 0, max: 0, said: 'A New York time from 09:30 to 15:55, like 15:55' },
};
export const TRADER_FLAT_BY_EARLIEST = '09:30';
export const TRADER_FLAT_BY_LATEST = '15:55';

/** "25,000": a whole number as a box shows it. */
export function fmtWhole(value: number): string {
  return Math.round(value).toLocaleString('en-US');
}

/** A whole number from `min` to `max`, read past "$", commas and spaces; null for anything else. */
export function parseWhole(raw: string, min: number, max: number): number | null {
  const cleaned = raw.replace(/[$,\s]/g, '');
  if (!/^\d+$/.test(cleaned)) return null;
  const value = Number(cleaned);
  return value >= min && value <= max ? value : null;
}

/** "HH:MM" from 09:30 to 15:55, read past a trailing "ET" and a missing leading zero ("9:45"); null otherwise. */
export function parseFlatBy(raw: string): string | null {
  const match = /^(\d{1,2}):(\d{2})$/.exec(raw.replace(/et$/i, '').trim());
  if (!match) return null;
  const time = `${match[1].padStart(2, '0')}:${match[2]}`;
  if (Number(match[2]) > 59) return null;
  return time >= TRADER_FLAT_BY_EARLIEST && time <= TRADER_FLAT_BY_LATEST ? time : null;
}

/** Your order size limit on one row, as your column shows it. */
export interface YouShown {
  text: string;
  /** False for "no limit": the mockup's dashed box. */
  set: boolean;
}

/**
 * Your order size limit's one field across Paper and Sim: the number when both hold the same, both named when they
 * differ ("Paper 100 · Sim 200"), "no limit" when neither is set; null until it has been read.
 */
export function youOrderSize(
  venues: { paper: number | null; sim: number | null } | null, dollars: boolean,
): YouShown | null {
  if (!venues) return null;
  const say = (v: number | null) => (v === null ? TRADER_YOU_NO_LIMIT : `${dollars ? '$' : ''}${fmtWhole(v)}`);
  if (venues.paper === null && venues.sim === null) return { text: TRADER_YOU_NO_LIMIT, set: false };
  if (venues.paper === venues.sim) return { text: say(venues.paper), set: true };
  return { text: `Paper ${say(venues.paper)} · Sim ${say(venues.sim)}`, set: true };
}
