/**
 * Settings > Loss limits: one column per trader (ADR 072 decision 7; approved mockup brain-switches v1, section 4).
 * You, Claude and The brain, each with its daily loss limit, max shares, risk a trade, budget and flat by.
 *
 * Each box saves at once, on Enter or when it is left: a daily loss limit to the loss limit's own setting (the
 * caller's `saveLine`), Claude's and the brain's other four to `PUT /api/traders/{trader}/limits`. Your column
 * shows your existing settings: your loss line is set here; your max shares and risk are your order size limit on
 * Paper and Sim (ADR 064), shown here and set in the box below; budget and flat by are not yours.
 */
import { Brain, Sparkles, User, type LucideIcon } from 'lucide-react';
import { useEffect, useState, type KeyboardEvent } from 'react';
import { OWNER_COLORS, type AiTrader } from '../constantGroups/owners';
import { useOrderSizeLimitSettings, type OrderSizeLimitField } from '../order_size_limit';
import { whyProps } from '../ux';
import type { LossLimitPatch, LossLimitSettings } from './lossLimitApi';
import { LossLimitTip } from './LossLimitTip';
import {
  LOSS_LIMIT_OFF_PLACEHOLDER,
  LOSS_LIMIT_WHOLE_DOLLARS_OR_OFF,
} from './lossLimitWords';
import {
  fetchTraderLimits,
  saveTraderLimits,
  type TraderLimitsPatch,
  type TraderLimitsView,
} from './traderLimitsApi';
import {
  TRADER_COLUMN_NAMES,
  TRADER_COLUMNS,
  TRADER_LIMIT_RULES,
  TRADER_LIMITS_BUSY_READING,
  TRADER_LIMITS_BUSY_SAVING,
  TRADER_LIMITS_LABEL,
  TRADER_LIMITS_READ_FAILED,
  TRADER_LIMITS_SAVE_FAILED,
  TRADER_LOSS_KEYS,
  TRADER_ROWS,
  TRADER_TIME_ZONE,
  TRADER_UNREAD,
  TRADER_YOU_BUDGET,
  TRADER_YOU_FLAT_BY,
  TRADER_YOU_NOT_YOURS,
  TRADER_YOU_SET_BELOW,
  fmtWhole,
  parseFlatBy,
  parseWhole,
  youOrderSize,
  type TraderColumn,
  type TraderRow,
  type TraderRowWords,
} from './traderLimitsWords';

const LOSS_MIN_USD = 10;
const LOSS_MAX_USD = 1_000_000;
const ICONS: Record<TraderColumn, LucideIcon> = { you: User, claude: Sparkles, brain: Brain };
/** Your order size limit's field behind each of your shown rows. */
const YOU_ORDER_SIZE: Partial<Record<TraderRow, OrderSizeLimitField>> = {
  max_shares: 'max_shares', risk_usd: 'max_risk_usd',
};
const YOU_NOT_YOURS: Partial<Record<TraderRow, string>> = { budget_usd: TRADER_YOU_BUDGET, flat_by: TRADER_YOU_FLAT_BY };

type Drafts = Record<string, string>;
const cellId = (col: TraderColumn, row: TraderRow): string => `${col}:${row}`;

function draftsOf(settings: LossLimitSettings | null, limits: TraderLimitsView | null): Drafts {
  const out: Drafts = {};
  for (const col of TRADER_COLUMNS) {
    const line = settings ? settings[TRADER_LOSS_KEYS[col]] : null;
    out[cellId(col, 'loss')] = line == null ? '' : fmtWhole(line);
    if (col === 'you' || !limits) continue;
    const mine = limits[col];
    out[cellId(col, 'max_shares')] = fmtWhole(mine.max_shares);
    out[cellId(col, 'risk_usd')] = fmtWhole(mine.risk_usd);
    out[cellId(col, 'budget_usd')] = fmtWhole(mine.budget_usd);
    out[cellId(col, 'flat_by')] = mine.flat_by;
  }
  return out;
}

/** The trader's mark: its icon on a tile of its own colour, the one every split of the desk uses. */
function TraderHead({ col }: { col: TraderColumn }) {
  const Icon = ICONS[col];
  return (
    <span className="trader-limits__who">
      <span className="trader-limits__mark" style={{ background: OWNER_COLORS[col] }} aria-hidden="true">
        <Icon size={12} strokeWidth={2} />
      </span>
      {TRADER_COLUMN_NAMES[col]}
    </span>
  );
}

export interface TraderLimitsTableProps {
  /** The loss limit's setting; null until it has been read. */
  settings: LossLimitSettings | null;
  /** Save one trader's daily loss limit (the loss limit's own setting). */
  saveLine: (patch: LossLimitPatch) => void;
  /** The loss limit is being read or saved: every box waits, and `lockedWhy` says so. */
  locked: boolean;
  lockedWhy: string;
  /** Say why a box was refused or a save failed; null clears it. */
  onError: (message: string | null) => void;
  errorId?: string;
}

export function TraderLimitsTable({ settings, saveLine, locked, lockedWhy, onError, errorId }: TraderLimitsTableProps) {
  const [limits, setLimits] = useState<TraderLimitsView | null>(null);
  const [drafts, setDrafts] = useState<Drafts>({});
  const [saving, setSaving] = useState(false);
  const orderSize = useOrderSizeLimitSettings();

  useEffect(() => {
    let live = true;
    fetchTraderLimits()
      .then(view => live && setLimits(view))
      .catch((e: unknown) => live && onError(`${TRADER_LIMITS_READ_FAILED}: ${e instanceof Error ? e.message : e}`));
    return () => {
      live = false;
    };
  }, [onError]);

  useEffect(() => {
    setDrafts(draftsOf(settings, limits));
  }, [settings, limits]);

  const saveLimit = async (trader: AiTrader, patch: TraderLimitsPatch) => {
    setSaving(true);
    try {
      setLimits(await saveTraderLimits(trader, patch));
      onError(null);
    } catch (e) {
      onError(`${TRADER_LIMITS_SAVE_FAILED}: ${e instanceof Error ? e.message : e}`);
      setDrafts(draftsOf(settings, limits));
    } finally {
      setSaving(false);
    }
  };

  /** A daily loss limit's empty box saves as no line; every other box always holds a value. */
  const commit = (col: TraderColumn, row: TraderRow) => {
    const raw = drafts[cellId(col, row)] ?? '';
    if (row === 'loss') {
      if (!settings) return;
      const key = TRADER_LOSS_KEYS[col];
      const off = raw.trim() === '';
      const value = off ? null : parseWhole(raw, LOSS_MIN_USD, LOSS_MAX_USD);
      if (!off && value === null) {
        onError(LOSS_LIMIT_WHOLE_DOLLARS_OR_OFF);
        return;
      }
      if (value !== (settings[key] ?? null)) {
        saveLine({ [key]: value });
        return;
      }
    } else {
      if (col === 'you' || !limits) return;
      const rule = TRADER_LIMIT_RULES[row];
      const value = row === 'flat_by' ? parseFlatBy(raw) : parseWhole(raw, rule.min, rule.max);
      if (value === null) {
        onError(rule.said);
        return;
      }
      if (value !== limits[col][row]) {
        void saveLimit(col, { [row]: value } as TraderLimitsPatch);
        return;
      }
    }
    onError(null);
    setDrafts(draftsOf(settings, limits));      // unchanged: the box reads as saved again ("25000" -> "25,000")
  };

  const input = (col: TraderColumn, words: TraderRowWords) => {
    const id = cellId(col, words.row);
    const isLine = words.row === 'loss';
    const waiting = isLine ? locked : locked || saving || !limits;
    const why = isLine || locked ? lockedWhy : saving ? TRADER_LIMITS_BUSY_SAVING : TRADER_LIMITS_BUSY_READING;
    const onKey = (e: KeyboardEvent<HTMLInputElement>) => {
      if (e.key === 'Enter') commit(col, words.row);
    };
    return (
      <span className={`trader-limits__field is-${words.unit}`}>
        {words.unit === 'usd' ? <span className="trader-limits__unit" aria-hidden="true">$</span> : null}
        <input
          id={`trader-limit-${col}-${words.row}`}
          inputMode={words.unit === 'time' ? 'text' : 'numeric'}
          aria-label={`${TRADER_COLUMN_NAMES[col]} ${words.label}`}
          value={drafts[id] ?? ''}
          placeholder={isLine ? LOSS_LIMIT_OFF_PLACEHOLDER : undefined}
          disabled={waiting}
          {...whyProps(waiting, why)}
          onChange={(e) => {
            const text = e.target.value;
            setDrafts(d => ({ ...d, [id]: text }));
          }}
          onBlur={() => commit(col, words.row)}
          onKeyDown={onKey}
          aria-describedby={errorId}
        />
        {words.unit === 'time' ? <span className="trader-limits__unit" aria-hidden="true">{TRADER_TIME_ZONE}</span> : null}
      </span>
    );
  };

  /** Your column past the loss line: your order size limit as it stands, or a row that is not yours. */
  const yours = (words: TraderRowWords) => {
    const notYours = YOU_NOT_YOURS[words.row];
    if (notYours) {
      return <span className="trader-limits__field is-na" title={TRADER_YOU_NOT_YOURS}>{notYours}</span>;
    }
    const field = YOU_ORDER_SIZE[words.row];
    const venues = orderSize && field
      ? { paper: orderSize.venues.paper[field], sim: orderSize.venues.sim[field] }
      : null;
    const shown = youOrderSize(venues, words.unit === 'usd');
    return (
      <span
        className={`trader-limits__field is-shown${shown?.set ? '' : ' is-na'}`}
        title={TRADER_YOU_SET_BELOW}
        data-testid={`trader-limit-you-${words.row}`}
      >
        {shown ? shown.text : TRADER_UNREAD}
      </span>
    );
  };

  return (
    <table className="trader-limits" aria-label={TRADER_LIMITS_LABEL} data-testid="trader-limits">
      <thead>
        <tr>
          <th />
          {TRADER_COLUMNS.map(col => <th key={col} scope="col"><TraderHead col={col} /></th>)}
        </tr>
      </thead>
      <tbody>
        {TRADER_ROWS.map(words => (
          <tr key={words.row}>
            <th scope="row"><LossLimitTip label={words.label} tip={words.tip} /></th>
            {TRADER_COLUMNS.map(col => (
              <td key={col}>{col === 'you' && words.row !== 'loss' ? yours(words) : input(col, words)}</td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  );
}
