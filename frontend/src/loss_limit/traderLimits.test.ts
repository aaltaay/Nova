/**
 * Each trader's limits (ADR 072 decision 7): how a box reads and is read, and Nova's answer on the wire.
 */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { fetchTraderLimits, readTraderLimits, saveTraderLimits } from './traderLimitsApi';
import { fmtWhole, parseFlatBy, parseWhole, youOrderSize } from './traderLimitsWords';

const net = vi.hoisted(() => ({ novaFetch: vi.fn() }));
vi.mock('../api/novaFetch', () => net);

const LIMITS = { max_shares: 1000, risk_usd: 2500, budget_usd: 25000, flat_by: '15:55' };
const BODY = { traders: { claude: { limits: { ...LIMITS, max_shares: 100 } }, brain: { limits: LIMITS, switch: {} } } };

function answer(status: number, body: unknown) {
  return { ok: status >= 200 && status < 300, status, text: async () => JSON.stringify(body) };
}

afterEach(() => vi.clearAllMocks());

describe('a limit box', () => {
  it('shows whole numbers with commas', () => {
    expect([fmtWhole(25000), fmtWhole(500), fmtWhole(1000000)]).toEqual(['25,000', '500', '1,000,000']);
  });

  it('reads a whole number in range past "$", commas and spaces, and nothing else', () => {
    expect(parseWhole('$25,000', 100, 1_000_000)).toBe(25000);
    expect(parseWhole(' 1 000 ', 1, 10_000)).toBe(1000);
    for (const bad of ['', '12.5', '-5', 'abc', '0', '10001']) expect(parseWhole(bad, 1, 10_000)).toBeNull();
  });

  it('reads a flat-by time from 09:30 to 15:55, New York time', () => {
    expect(parseFlatBy('15:55')).toBe('15:55');
    expect(parseFlatBy('9:45')).toBe('09:45');
    expect(parseFlatBy('10:30 ET')).toBe('10:30');
    for (const bad of ['', '15:56', '16:00', '09:29', '12:60', '1555', 'noon', '3:55']) expect(parseFlatBy(bad)).toBeNull();
  });

  it('says your order size limit across Paper and Sim', () => {
    expect(youOrderSize(null, false)).toBeNull();
    expect(youOrderSize({ paper: null, sim: null }, false)).toEqual({ text: 'no limit', set: false });
    expect(youOrderSize({ paper: 100, sim: 100 }, false)).toEqual({ text: '100', set: true });
    expect(youOrderSize({ paper: 50, sim: 50 }, true)).toEqual({ text: '$50', set: true });
    expect(youOrderSize({ paper: 1000, sim: null }, false)).toEqual({ text: 'Paper 1,000 · Sim no limit', set: true });
  });
});

describe('the traders\' limits on the wire', () => {
  it('reads both traders out of GET /api/traders', async () => {
    net.novaFetch.mockResolvedValue(answer(200, BODY));
    expect(await fetchTraderLimits()).toEqual({ claude: { ...LIMITS, max_shares: 100 }, brain: LIMITS });
    expect(net.novaFetch.mock.calls[0][0]).toMatch(/\/api\/traders$/);
  });

  it('refuses an answer with a trader or a limit missing', () => {
    expect(() => readTraderLimits(null)).toThrow('unreadable');
    expect(() => readTraderLimits({ traders: { claude: { limits: LIMITS } } })).toThrow('no limits for brain');
    expect(() => readTraderLimits({ traders: { claude: { limits: { ...LIMITS, flat_by: 1555 } }, brain: { limits: LIMITS } } }))
      .toThrow('no limits for claude');
  });

  it('saves one trader\'s patch with PUT and reads the answer', async () => {
    net.novaFetch.mockResolvedValue(answer(200, BODY));
    await saveTraderLimits('brain', { max_shares: 500 });
    const [url, init] = net.novaFetch.mock.calls[0];
    expect(url).toMatch(/\/api\/traders\/brain\/limits$/);
    expect(init).toMatchObject({ method: 'PUT', body: '{"max_shares":500}' });
  });

  it('throws a refusal in Nova\'s own words', async () => {
    net.novaFetch.mockResolvedValue(answer(400, { detail: { code: 'TRADER_LIMITS_INVALID', error: 'Flat by is 09:30 to 15:55 ET.' } }));
    await expect(saveTraderLimits('claude', { flat_by: '16:00' })).rejects.toThrow('Flat by is 09:30 to 15:55 ET.');
    net.novaFetch.mockResolvedValue({ ok: false, status: 502, text: async () => 'bad gateway' });
    await expect(fetchTraderLimits()).rejects.toThrow('HTTP 502');
  });
});
