/**
 * The catalyst classifier's verdict (ADR 024; backend `catalysts/live.py` WIRE_KEYS): what a
 * symbol's news since the prior session's close actually is -- not merely that an article exists.
 * Carried on scanner rows (`row.catalyst`), the setup board's pillars and the Trader's News panel.
 */
export type CatalystVerdictKind =
  | 'catalyst'
  | 'negative'
  | 'routine_only'
  | 'noise_only'
  | 'none_found'
  | 'not_checked';

export interface CatalystVerdict {
  verdict: CatalystVerdictKind;
  category: string | null;
  strength: 'strong' | 'weak' | null;
  /** The representative item's title. EDGAR titles read "<form: items> | <release headline>". */
  title: string | null;
  /** alpaca | edgar | globenewswire | prnewswire | newsfile | fda */
  source: string | null;
  /** Epoch seconds. */
  published_ts: number | null;
  url: string | null;
  /** A dilution / delisting item was also in the window. */
  negative_too: boolean;
  rules_version: string;
  /** Sources that looked across the whole window (alpaca, edgar, globenewswire, prnewswire, newsfile). */
  sources_answered?: string[];
  /** Items read in the window. */
  n_items?: number;
  /**
   * A Nasdaq T1 / T12 halt inside the window with no resumption yet: the news is coming. `null` is unknown --
   * Nasdaq's halt list was not answering -- and is never read as "no halt" (#897); a verdict without the field
   * predates it and reads `false`. `halt_code` beside a `null` is the last read's, not a fresh fact.
   */
  news_pending?: boolean | null;
  halt_code?: string | null;
  /**
   * The prior session's own release (rules v8): the best catalyst or dilution item the live catalyst feed
   * recorded from that session's 04:00 ET open to its close. Shown, never counted in the verdict; null when
   * none is on file (and always in Sim playback).
   */
  prior_session?: CatalystPriorSession | null;
}

export interface CatalystPriorSession {
  kind: 'catalyst' | 'negative';
  category: string | null;
  strength: 'strong' | 'weak' | null;
  /** A raise announced with it (a crypto treasury PIPE). */
  dilution: boolean;
  title: string | null;
  source: string | null;
  /** Epoch seconds. */
  published_ts: number | null;
  url: string | null;
}

/** One item the verdict read, as the News panel lists it (`GET /api/catalysts/{symbol}`). */
export interface CatalystItem {
  item_id: string | null;
  source: string | null;
  publisher: string | null;
  published_ts: number;
  title: string | null;
  url: string | null;
  kind: 'catalyst' | 'negative' | 'routine' | 'noise';
  category: string;
  strength: 'strong' | 'weak' | null;
  dilution: boolean;
}

export interface CatalystPanel {
  schema_version: number;
  symbol: string;
  generated_at: number;
  window_start: number;
  /** Null: no source looked yet -- unknown, never "no news". */
  verdict: CatalystVerdict | null;
  items: CatalystItem[];
  items_total: number;
  /**
   * Set on a Sim replay desk (operator report, 2026-10-12): the replayed symbol-day's news as known at the
   * playhead (`at`, also `generated_at`), from the catalyst backfill. `on_file` false: the day's backfill does
   * not hold the symbol, so the verdict is unknown -- never today's news. Null on the live desk.
   */
  replay?: CatalystReplay | null;
}

export interface CatalystReplay {
  session_date: string;
  at: number;
  on_file: boolean;
}
