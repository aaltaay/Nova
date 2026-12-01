/**
 * Settings > Loss limits (ADR 056, ADR 072): the account's daily loss limit, then one column per trader -- You,
 * Claude and The brain (approved mockup brain-switches v1, section 4; `TraderLimitsTable`) --, then the three
 * checkboxes, which apply to every line. The account line stops everyone; each trader's own line counts only the
 * trades it opened. Two words a row and the rule in a hover tip, as the approved v4 form. Each change saves at
 * once; a box saves on Enter or when it is left.
 */
import { useCallback, useEffect, useState, type KeyboardEvent } from 'react';
import { whyProps } from '../ux';
import { fetchLossLimit, saveLossLimit, type LossLimitPatch, type LossLimitSettings } from './lossLimitApi';
import { LossLimitTip } from './LossLimitTip';
import {
  LOSS_LIMIT_ACCOUNT_NOTE,
  LOSS_LIMIT_AUTO_SELL_LABEL,
  LOSS_LIMIT_AUTO_SELL_NOTE,
  LOSS_LIMIT_AUTO_SELL_TIP,
  LOSS_LIMIT_BUSY_READING,
  LOSS_LIMIT_BUSY_SAVING,
  LOSS_LIMIT_DAILY_LABEL,
  LOSS_LIMIT_DAILY_TIP,
  LOSS_LIMIT_NO_NEW_BUYS_LABEL,
  LOSS_LIMIT_NO_NEW_BUYS_TIP,
  LOSS_LIMIT_READ_FAILED,
  LOSS_LIMIT_SAVE_FAILED,
  LOSS_LIMIT_WARN_LABEL,
  LOSS_LIMIT_WARN_TIP,
  LOSS_LIMIT_WHOLE_DOLLARS,
} from './lossLimitWords';
import { TraderLimitsTable } from './TraderLimitsTable';
import { fmtWhole } from './traderLimitsWords';
import './lossLimits.css';

const MIN_USD = 10;
const MAX_USD = 1_000_000;
const ERROR_ID = 'loss-limit-error';

/** Whole dollars in range, or null. */
export function parseLimitUsd(raw: string): number | null {
  const cleaned = raw.replace(/[$,\s]/g, '');
  if (!/^\d+$/.test(cleaned)) return null;
  const value = Number(cleaned);
  return value >= MIN_USD && value <= MAX_USD ? value : null;
}

export function LossLimitsSection() {
  const [settings, setSettings] = useState<LossLimitSettings | null>(null);
  const [draft, setDraft] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let live = true;
    fetchLossLimit()
      .then((view) => {
        if (!live) return;
        setSettings(view.settings);
        setError(view.settings.error);
      })
      .catch((e: unknown) => live && setError(`${LOSS_LIMIT_READ_FAILED}: ${e instanceof Error ? e.message : e}`));
    return () => {
      live = false;
    };
  }, []);

  // Every box reads what is saved: after a read, a save, and a save that failed.
  useEffect(() => {
    if (settings) setDraft(fmtWhole(settings.limit_usd));
  }, [settings]);

  const save = useCallback(async (patch: LossLimitPatch) => {
    setBusy(true);
    try {
      const view = await saveLossLimit(patch);
      setSettings(view.settings);
      setError(null);
    } catch (e) {
      setError(`${LOSS_LIMIT_SAVE_FAILED}: ${e instanceof Error ? e.message : e}`);
      setSettings(current => (current ? { ...current } : current));   // a new object, the same values
    } finally {
      setBusy(false);
    }
  }, []);

  const saveLine = useCallback((patch: LossLimitPatch) => void save(patch), [save]);

  /** The account's daily loss limit always has dollars. */
  const commitAccount = () => {
    if (!settings) return;
    const value = parseLimitUsd(draft);
    if (value == null) {
      setError(LOSS_LIMIT_WHOLE_DOLLARS);
      return;
    }
    if (value !== settings.limit_usd) {
      void save({ limit_usd: value });
      return;
    }
    setError(null);
    setDraft(fmtWhole(settings.limit_usd));
  };

  const locked = !settings || busy;
  const lockedWhy = !settings ? LOSS_LIMIT_BUSY_READING : LOSS_LIMIT_BUSY_SAVING;

  const check = (key: 'warn' | 'no_new_buys' | 'auto_sell', label: string, tip: string, note?: string) => (
    <label className="loss-limit-check" htmlFor={`loss-limit-${key}`}>
      <input
        id={`loss-limit-${key}`}
        type="checkbox"
        checked={settings ? settings[key] : false}
        disabled={locked}
        {...whyProps(locked, lockedWhy)}
        onChange={(e) => {
          const patch: LossLimitPatch = {};
          patch[key] = e.target.checked;
          void save(patch);
        }}
      />
      <LossLimitTip label={key === 'auto_sell' ? <strong>{label}</strong> : label} tip={tip} />
      {note ? <span className="loss-limit-note">{note}</span> : null}
    </label>
  );

  return (
    <section className="settings-block loss-limits" data-testid="loss-limits-settings">
      <div className="loss-limit-row">
        <label htmlFor="loss-limit-usd">
          <LossLimitTip label={LOSS_LIMIT_DAILY_LABEL} tip={LOSS_LIMIT_DAILY_TIP} />
        </label>
        <span className="loss-limit-dollars">
          <span className="trader-limits__field is-usd">
            <span className="trader-limits__unit" aria-hidden="true">$</span>
            <input
              id="loss-limit-usd"
              inputMode="numeric"
              value={draft}
              disabled={locked}
              {...whyProps(locked, lockedWhy)}
              onChange={(e) => setDraft(e.target.value)}
              onBlur={commitAccount}
              onKeyDown={(e: KeyboardEvent<HTMLInputElement>) => {
                if (e.key === 'Enter') commitAccount();
              }}
              aria-describedby={error ? ERROR_ID : undefined}
            />
          </span>
          <span className="loss-limit-note">{LOSS_LIMIT_ACCOUNT_NOTE}</span>
        </span>
      </div>
      <TraderLimitsTable
        settings={settings}
        saveLine={saveLine}
        locked={locked}
        lockedWhy={lockedWhy}
        onError={setError}
        errorId={error ? ERROR_ID : undefined}
      />
      <div className="loss-limit-rule" />
      {check('warn', LOSS_LIMIT_WARN_LABEL, LOSS_LIMIT_WARN_TIP)}
      {check('no_new_buys', LOSS_LIMIT_NO_NEW_BUYS_LABEL, LOSS_LIMIT_NO_NEW_BUYS_TIP)}
      {check('auto_sell', LOSS_LIMIT_AUTO_SELL_LABEL, LOSS_LIMIT_AUTO_SELL_TIP, LOSS_LIMIT_AUTO_SELL_NOTE)}
      {(settings?.notes ?? []).map(note => (
        <p className="loss-limit-note loss-limit-said" key={note} role="note">{note}</p>
      ))}
      {error ? (
        <p className="loss-limit-error" id={ERROR_ID} role="alert">{error}</p>
      ) : null}
    </section>
  );
}
