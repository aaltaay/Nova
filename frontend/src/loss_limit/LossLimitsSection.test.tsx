/**
 * @vitest-environment jsdom
 *
 * Settings > Loss limits (ADR 056, ADR 072): the account's line, one column per trader, and three checkboxes,
 * each saved at once.
 */
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { LossLimitPatch, LossLimitSettings, LossLimitView } from './lossLimitApi';
import { LossLimitsSection } from './LossLimitsSection';
import type { TraderLimitsPatch, TraderLimitsView } from './traderLimitsApi';

const api = vi.hoisted(() => ({
  fetchLossLimit: vi.fn(),
  saveLossLimit: vi.fn(),
}));
vi.mock('./lossLimitApi', () => api);
const traders = vi.hoisted(() => ({
  fetchTraderLimits: vi.fn(),
  saveTraderLimits: vi.fn(),
}));
vi.mock('./traderLimitsApi', () => traders);
const orderSize = vi.hoisted(() => ({ settings: null as unknown }));
vi.mock('../order_size_limit', () => ({ useOrderSizeLimitSettings: () => orderSize.settings }));

const SETTINGS: LossLimitSettings = {
  limit_usd: 2000, you_usd: null, claude_usd: 500, brain_usd: 500, warn: true, no_new_buys: true, auto_sell: false,
  set_at: null, source: 'default', error: null,
};
const LIMITS: TraderLimitsView = {
  claude: { max_shares: 100, risk_usd: 50, budget_usd: 25000, flat_by: '15:55' },
  brain: { max_shares: 1000, risk_usd: 2500, budget_usd: 25000, flat_by: '15:55' },
};

function view(settings: Partial<LossLimitSettings> = {}): LossLimitView {
  return { schema_version: 3, settings: { ...SETTINGS, ...settings }, day: '2026-10-15', until: 0, accounts: {}, error: null };
}

function venues(paper: [number | null, number | null], sim: [number | null, number | null]) {
  return { venues: {
    paper: { max_shares: paper[0], max_risk_usd: paper[1] },
    sim: { max_shares: sim[0], max_risk_usd: sim[1] },
  } };
}

const box = (col: string, row: string) => document.getElementById(`trader-limit-${col}-${row}`) as HTMLInputElement;
const account = () => document.getElementById('loss-limit-usd') as HTMLInputElement;

async function mount() {
  await act(async () => {
    render(<LossLimitsSection />);
  });
  await act(async () => { await Promise.resolve(); });
}

async function type(input: HTMLInputElement, value: string, how: 'enter' | 'blur' = 'enter') {
  fireEvent.change(input, { target: { value } });
  await act(async () => {
    if (how === 'enter') fireEvent.keyDown(input, { key: 'Enter' });
    else fireEvent.blur(input);
  });
}

beforeEach(() => {
  orderSize.settings = null;
  api.fetchLossLimit.mockResolvedValue(view());
  api.saveLossLimit.mockImplementation(async (patch: LossLimitPatch) => view(patch));
  traders.fetchTraderLimits.mockResolvedValue(LIMITS);
  traders.saveTraderLimits.mockImplementation(async (trader: 'claude' | 'brain', patch: TraderLimitsPatch) => (
    { ...LIMITS, [trader]: { ...LIMITS[trader], ...patch } }
  ));
});

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe('LossLimitsSection', () => {
  it('shows the account limit and the three checkboxes as saved', async () => {
    await mount();
    expect(account().value).toBe('2,000');
    expect(screen.getByText('the whole account')).toBeTruthy();
    const warn = document.getElementById('loss-limit-warn') as HTMLInputElement;
    const noNewBuys = document.getElementById('loss-limit-no_new_buys') as HTMLInputElement;
    const autoSell = document.getElementById('loss-limit-auto_sell') as HTMLInputElement;
    expect([warn.checked, noNewBuys.checked, autoSell.checked]).toEqual([true, true, false]);
    expect(screen.getByText('Warn me')).toBeTruthy();
    expect(screen.getByText('No new buys')).toBeTruthy();
    expect(screen.getByText('Auto sell')).toBeTruthy();
  });

  it('saves a checkbox at once, with only its own key', async () => {
    await mount();
    await act(async () => {
      fireEvent.click(document.getElementById('loss-limit-auto_sell') as HTMLInputElement);
    });
    expect(api.saveLossLimit).toHaveBeenCalledTimes(1);
    expect(api.saveLossLimit).toHaveBeenCalledWith({ auto_sell: true });
    expect((document.getElementById('loss-limit-auto_sell') as HTMLInputElement).checked).toBe(true);
  });

  it('refuses an account limit that is not whole dollars in range, says why, and saves nothing', async () => {
    await mount();
    for (const bad of ['12.50', '5', 'abc']) {
      await type(account(), bad);
      expect(screen.getByRole('alert').textContent).toBe('Whole dollars, $10 to $1,000,000');
    }
    expect(api.saveLossLimit).not.toHaveBeenCalled();
  });

  it('saves a new account limit on Enter', async () => {
    await mount();
    await type(account(), '$1,500');
    expect(api.saveLossLimit).toHaveBeenCalledWith({ limit_usd: 1500 });
    expect(account().value).toBe('1,500');
  });

  it('has one column per trader with each one\'s limits as saved (ADR 072)', async () => {
    await mount();
    const head = [...document.querySelectorAll('[data-testid="trader-limits"] thead th')].map(th => th.textContent);
    expect(head).toEqual(['', 'You', 'Claude', 'The brain']);
    const rows = [...document.querySelectorAll('[data-testid="trader-limits"] tbody th')].map(th => th.textContent);
    const labels = ['Daily loss limit', 'Max shares', 'Risk a trade', 'Budget', 'Flat by'];
    expect(rows).toHaveLength(labels.length);
    labels.forEach((label, i) => expect(rows[i]?.startsWith(label)).toBe(true));
    expect(['loss', 'max_shares', 'risk_usd', 'budget_usd', 'flat_by'].map(r => box('claude', r).value))
      .toEqual(['500', '100', '50', '25,000', '15:55']);
    expect(['loss', 'max_shares', 'risk_usd', 'budget_usd', 'flat_by'].map(r => box('brain', r).value))
      .toEqual(['500', '1,000', '2,500', '25,000', '15:55']);
    expect(screen.getByLabelText('The brain Max shares')).toBe(box('brain', 'max_shares'));
  });

  it('shows your line empty as no line, and no boxes for what is not yours', async () => {
    await mount();
    expect(box('you', 'loss').value).toBe('');
    expect(box('you', 'loss').placeholder).toBe('off');
    for (const row of ['max_shares', 'risk_usd', 'budget_usd', 'flat_by']) expect(box('you', row)).toBeNull();
    expect(screen.getByText('the account')).toBeTruthy();
    expect(screen.getByText('yours')).toBeTruthy();
  });

  it('shows your order size limit in your column: unread, none, one number, or both venues named', async () => {
    await mount();
    expect(screen.getByTestId('trader-limit-you-max_shares').textContent).toBe('…');
    cleanup();
    orderSize.settings = venues([null, null], [null, null]);
    await mount();
    expect(screen.getByTestId('trader-limit-you-max_shares').textContent).toBe('no limit');
    expect(screen.getByTestId('trader-limit-you-max_shares').className).toContain('is-na');
    cleanup();
    orderSize.settings = venues([100, 50], [200, 50]);
    await mount();
    expect(screen.getByTestId('trader-limit-you-max_shares').textContent).toBe('Paper 100 · Sim 200');
    expect(screen.getByTestId('trader-limit-you-risk_usd').textContent).toBe('$50');
  });

  it('saves a trader\'s loss line to the loss limit, and an emptied box as no line', async () => {
    api.saveLossLimit.mockImplementation(async (patch: LossLimitPatch) => view({ you_usd: 300, ...patch }));
    api.fetchLossLimit.mockResolvedValue(view({ you_usd: 300 }));
    await mount();
    await type(box('claude', 'loss'), '750');
    expect(api.saveLossLimit).toHaveBeenLastCalledWith({ claude_usd: 750 });
    await type(box('brain', 'loss'), '', 'blur');
    expect(api.saveLossLimit).toHaveBeenLastCalledWith({ brain_usd: null });
    await type(box('you', 'loss'), '', 'blur');
    expect(api.saveLossLimit).toHaveBeenLastCalledWith({ you_usd: null });
    expect(traders.saveTraderLimits).not.toHaveBeenCalled();
  });

  it('refuses a loss line out of its rule and says empty is no line', async () => {
    await mount();
    await type(box('you', 'loss'), '5');
    expect(screen.getByRole('alert').textContent).toBe('Whole dollars, $10 to $1,000,000, or empty for no line');
    expect(api.saveLossLimit).not.toHaveBeenCalled();
  });

  it('saves one trader\'s one limit to its own route, and shows it as saved', async () => {
    await mount();
    await type(box('brain', 'max_shares'), '500');
    expect(traders.saveTraderLimits).toHaveBeenCalledTimes(1);
    expect(traders.saveTraderLimits).toHaveBeenCalledWith('brain', { max_shares: 500 });
    expect(box('brain', 'max_shares').value).toBe('500');
    await type(box('claude', 'flat_by'), '9:45 ET', 'blur');
    expect(traders.saveTraderLimits).toHaveBeenLastCalledWith('claude', { flat_by: '09:45' });
    expect(box('claude', 'flat_by').value).toBe('09:45');
    expect(api.saveLossLimit).not.toHaveBeenCalled();
  });

  it('refuses a limit that breaks its rule, says the rule, and saves nothing', async () => {
    await mount();
    await type(box('claude', 'max_shares'), '0');
    expect(screen.getByRole('alert').textContent).toBe('Whole shares, 1 to 10,000');
    await type(box('brain', 'flat_by'), '16:00');
    expect(screen.getByRole('alert').textContent).toBe('A New York time from 09:30 to 15:55, like 15:55');
    await type(box('brain', 'budget_usd'), '50');
    expect(screen.getByRole('alert').textContent).toBe('Whole dollars, $100 to $1,000,000');
    expect(traders.saveTraderLimits).not.toHaveBeenCalled();
  });

  it('leaves an unchanged box alone and reads it as saved again', async () => {
    await mount();
    await type(box('brain', 'budget_usd'), '25000', 'blur');
    expect(traders.saveTraderLimits).not.toHaveBeenCalled();
    expect(box('brain', 'budget_usd').value).toBe('25,000');
  });

  it('says Nova\'s own words when a save is refused, and puts the saved value back', async () => {
    traders.saveTraderLimits.mockRejectedValue(new Error('Only you may change a trader\'s limits.'));
    await mount();
    await type(box('claude', 'risk_usd'), '75');
    expect(screen.getByRole('alert').textContent).toBe('The limit was not saved: Only you may change a trader\'s limits.');
    expect(box('claude', 'risk_usd').value).toBe('50');
  });

  it('says so when the traders\' limits cannot be read, and keeps their boxes waiting', async () => {
    traders.fetchTraderLimits.mockRejectedValue(new Error('HTTP 503'));
    await mount();
    expect(screen.getByRole('alert').textContent)
      .toBe("Nova could not read Claude's and the brain's limits: HTTP 503");
    expect(box('claude', 'max_shares').disabled).toBe(true);
    expect(box('claude', 'loss').disabled).toBe(false);
  });

  it('says what an upgrade dropped (the retired Bots line)', async () => {
    const note = 'The Bots line is retired (ADR 072): its limit was dropped. Claude and the brain each have their own line now.';
    api.fetchLossLimit.mockResolvedValue(view({ notes: [note] }));
    await mount();
    expect(screen.getByRole('note').textContent).toBe(note);
  });
});
