/**
 * Claude's and the brain's limits on the wire (ADR 072 decision 7; `architecture/schema/traders.md`, "The limits"):
 * read from `GET /api/traders`, saved one trader at a time with `PUT /api/traders/{trader}/limits`. A refusal comes
 * back in Nova's own words (`detail.error`) and is thrown as they are.
 */
import { API_BASE_URL } from '../constants';
import { novaFetch } from '../api/novaFetch';
import type { AiTrader } from '../constantGroups/owners';

export const TRADERS_API_PATH = '/api/traders';
export const traderLimitsPath = (trader: AiTrader): string => `${TRADERS_API_PATH}/${trader}/limits`;

export interface TraderLimits {
  /** The most shares one order may buy. */
  max_shares: number;
  /** The most dollars between an entry and its stop. */
  risk_usd: number;
  /** The most it may hold at once: open shares at the mark plus working entries. */
  budget_usd: number;
  /** "HH:MM" ET: Nova sells its shares then. */
  flat_by: string;
}
export type TraderLimitKey = keyof TraderLimits;
export type TraderLimitsPatch = Partial<TraderLimits>;
export type TraderLimitsView = Record<AiTrader, TraderLimits>;

const num = (v: unknown): number | null => (typeof v === 'number' && Number.isFinite(v) ? v : null);

function limitsOf(traders: Record<string, unknown>, trader: AiTrader): TraderLimits {
  const row = traders[trader];
  const limits = row && typeof row === 'object' ? (row as { limits?: unknown }).limits : null;
  const l = limits && typeof limits === 'object' ? (limits as Record<string, unknown>) : null;
  const shares = l ? num(l.max_shares) : null;
  const risk = l ? num(l.risk_usd) : null;
  const budget = l ? num(l.budget_usd) : null;
  const flatBy = l && typeof l.flat_by === 'string' ? l.flat_by : null;
  if (shares === null || risk === null || budget === null || flatBy === null) {
    throw new Error(`Nova's answer has no limits for ${trader}`);
  }
  return { max_shares: shares, risk_usd: risk, budget_usd: budget, flat_by: flatBy };
}

/** The two traders' limits out of a `GET /api/traders` answer; throws when one is missing. */
export function readTraderLimits(body: unknown): TraderLimitsView {
  const traders = body && typeof body === 'object' ? (body as { traders?: unknown }).traders : null;
  if (!traders || typeof traders !== 'object') throw new Error('Nova returned an unreadable answer');
  const rows = traders as Record<string, unknown>;
  return { claude: limitsOf(rows, 'claude'), brain: limitsOf(rows, 'brain') };
}

async function request(path: string, init: RequestInit = {}): Promise<TraderLimitsView> {
  const response = await novaFetch(`${API_BASE_URL}${path}`, init);
  const text = await response.text();
  let body: unknown = null;
  try {
    body = text ? JSON.parse(text) : null;
  } catch {
    body = null;
  }
  if (!response.ok) {
    const detail = (body as { detail?: unknown } | null)?.detail;
    const said = detail && typeof detail === 'object' ? (detail as { error?: unknown }).error : detail;
    throw new Error(typeof said === 'string' && said ? said : `HTTP ${response.status}`);
  }
  return readTraderLimits(body);
}

export function fetchTraderLimits(): Promise<TraderLimitsView> {
  return request(TRADERS_API_PATH);
}

export function saveTraderLimits(trader: AiTrader, patch: TraderLimitsPatch): Promise<TraderLimitsView> {
  return request(traderLimitsPath(trader), {
    method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(patch),
  });
}
