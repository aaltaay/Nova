import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { IBKR_DEPTH_REFUSED_RETRY_MAX_MS, IBKR_DEPTH_RETRY_MAX_MS, LANE_PANE_DEPTH, WS_BASE_URL } from '../constants';
import { SAMPLE_LIVE_FEED_ABSENT } from '../sample_data/sampleCopy';
import { onSampleDesk } from '../sample_data/sampleOrderGuard';
import { shouldKeepPriorBook } from './depthBookGuards';
import { applyBookWatchFrame, type BookWatchState } from './bookWatch';
import { documentVisible, LaneWait, type LaneWaitWords } from './laneWait';
import { readLuldFrame, type LuldView } from './luld';
import type { DepthBook } from './types';
import { countSocketMessage, frameBytes } from '../perf/perfCounters';
import { firstBookWords, forgetBook, noteBeat, noteBookFrame, noteLinkQuiet, noteRefused, noteSubscribed } from '../market_view';
import { LINK_PANE_DEPTH } from '../constantGroups/market_view';
import { SocketWatch } from './socketWatch';
import { noteHeatBeat, noteHeatBook, noteHeatLine, noteHeatWatch } from '../heat_map';

interface DepthState {
  book: DepthBook | null;
  connected: boolean;
  l1Fallback: boolean;
  error: string | null;
  /** The book watcher's verdicts on this live line (ADR 033 amendment); null until its first frame. */
  watch: BookWatchState | null;
  /** No lane is on the stock (ADR 071): where your lane is; null while the pane has its line. */
  laneWait: LaneWaitWords | null;
  /** The stock's LULD bands, Nova's calculation (ADR 047); null until the first frame. */
  luld: LuldView | null;
  /** No first book past the backend's wait: its words for what IBKR has done (a beat's `first_book`, #913). */
  firstBookWait: string | null;
  /**
   * This socket has said nothing since this moment (desk clock, ms) and is being asked for again; null while it
   * speaks. Only a Level 2 that watches its link reports it (`watchLink`, the phone); absent otherwise.
   */
  quietSince?: number | null;
}

export interface DepthOptions {
  /**
   * A Trader tab's Level 2: its socket says so (`tab=1`), so the backend knows a hidden tab from a pane
   * shown elsewhere. Any Level 2 says whether it is in front (`front=1`), which moves your lane to its
   * stock (ADR 071).
   */
  traderTab?: boolean;
  /**
   * Watch the socket itself (`socketWatch.ts`): one that goes quiet is said (`quietSince`), holds new buys on the
   * stock, and is dropped and asked for again at once. For a page that is not on the PC (the phone).
   */
  watchLink?: boolean;
}

const EMPTY: DepthState = {
  book: null,
  connected: false,
  l1Fallback: false,
  error: null,
  watch: null,
  laneWait: null,
  luld: null,
  firstBookWait: null,
};

/**
 * Opens /ws/ibkr/depth/{symbol}, receives book updates.
 * Reconnects on disconnect. Keeps the last book visible across brief
 * reconnects so the ladder does not flash "Connecting depth…" every cycle.
 *
 * Symbol gate: ignore books / events from a stale WebSocket or whose
 * ``msg.symbol`` does not match the hook's current symbol. Without this,
 * a late NXTC book can paint under an MVO quote after a fast switch.
 *
 * Hidden live tabs keep the socket and latest book in refs. React / ladder
 * paint waits until ``uiActive`` so a background tab cannot burn the main thread.
 *
 * No lane on the stock (ADR 071): the backend sends `{type: "error", evicted: true, lane, ...}` and
 * closes. The hook then never reconnects by its backoff (LaneWait): it asks again when the operator
 * brings this Level 2 to the front (`uiActive` and the document visible) or clicks its words -- `front=1`,
 * your lane comes here -- or when the lanes poll finds a lane on its stock (`front=0`). The tab's Time &
 * Sales (useIbkrTape) waits with it and comes back the same way.
 */
export function useIbkrDepth(symbol: string | null, uiActive = true, options: DepthOptions = {}): DepthState {
  const traderTab = options.traderTab === true;
  const watchLink = options.watchLink === true;
  const [state, setState] = useState<DepthState>(EMPTY);
  const wsRef = useRef<WebSocket | null>(null);
  const backoffRef = useRef(1000);
  const mountedRef = useRef(true);
  // Tracks the pending setTimeout(connect, delay) from ws.onclose so the
  // cleanup below can cancel it. Without this, switching symbols right after
  // a stale connection closes lets that reconnect fire late: mountedRef is
  // back to true (set by the new effect run) but the closure still targets
  // the OLD symbol, so it opens a second WebSocket that overwrites wsRef --
  // orphaning the real (new-symbol) connection with no way to close it. The
  // orphan never sends a close frame, so the backend's per-symbol viewer
  // count for the old symbol never reaches zero and that depth slot leaks
  // for the rest of the session (see PROBLEM_LOG "IBKR_MAX_DEPTH_SYMBOLS
  // slots leak, Level 2 keeps reconnecting for every symbol after ~3
  // switches").
  const reconnectTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const uiActiveRef = useRef(uiActive);
  const bookRef = useRef<DepthBook | null>(null);
  const connectedRef = useRef(false);
  const l1FallbackRef = useRef(false);
  const errorRef = useRef<string | null>(null);
  const watchRef = useRef<BookWatchState | null>(null);
  const luldRef = useRef<LuldView | null>(null);
  const firstBookWaitRef = useRef<string | null>(null);
  // This symbol's wait for a lane; set by the socket effect.
  const lineRef = useRef<LaneWait | null>(null);
  // Since when this socket has said nothing (watchLink); null while it speaks.
  const quietSinceRef = useRef<number | null>(null);
  const watchLinkRef = useRef(watchLink);
  watchLinkRef.current = watchLink;

  useEffect(() => {
    uiActiveRef.current = uiActive;
    if (uiActive) lineRef.current?.wake();     // shown: your lane comes here
  }, [uiActive]);

  const commitUi = () => {
    if (!mountedRef.current) return;
    setState({
      book: bookRef.current,
      connected: connectedRef.current,
      l1Fallback: l1FallbackRef.current,
      error: errorRef.current,
      watch: watchRef.current,
      laneWait: lineRef.current?.waiting ?? null,
      luld: luldRef.current,
      firstBookWait: firstBookWaitRef.current,
      ...(watchLinkRef.current ? { quietSince: quietSinceRef.current } : {}),
    });
  };

  useLayoutEffect(() => {
    if (!uiActive) return;
    commitUi();
  }, [uiActive]);

  useEffect(() => {
    mountedRef.current = true;
    const symKey = symbol ? symbol.toUpperCase() : null;

    bookRef.current = null;
    connectedRef.current = false;
    l1FallbackRef.current = false;
    errorRef.current = null;
    watchRef.current = null;
    luldRef.current = null;
    firstBookWaitRef.current = null;
    lineRef.current = null;
    quietSinceRef.current = null;
    setState(EMPTY);

    if (!symKey) {
      return;
    }

    // V4: the sample desk takes no live IBKR depth line -- a stated absence instead.
    if (onSampleDesk()) {
      errorRef.current = SAMPLE_LIVE_FEED_ABSENT;
      setState({ ...EMPTY, error: SAMPLE_LIVE_FEED_ABSENT });
      return;
    }

    const inFront = () => uiActiveRef.current && documentVisible();
    const line = new LaneWait(symKey, LANE_PANE_DEPTH, {
      inFront,
      // A lane came to this stock, or the operator brought this Level 2 here: ask now.
      reconnect: (front) => {
        backoffRef.current = 1000;
        connect(front);
      },
      changed: () => {
        if (uiActiveRef.current) commitUi();
      },
    });
    lineRef.current = line;

    // The `front` the socket now open was asked with: a socket replaced for being quiet asks with the same one,
    // so a reconnect never moves your lane by itself (ADR 071).
    let frontNow = false;
    const speaks = () => {
      if (quietSinceRef.current == null) return;
      quietSinceRef.current = null;
      noteLinkQuiet(symKey, LINK_PANE_DEPTH, null);
      if (uiActiveRef.current) commitUi();
    };
    const watch = watchLink
      ? new SocketWatch({
          // Nothing from the PC on this socket: say so, hold new buys on the stock, and ask again now.
          quiet: (since) => {
            quietSinceRef.current = quietSinceRef.current ?? since;
            connectedRef.current = false;
            noteLinkQuiet(symKey, LINK_PANE_DEPTH, quietSinceRef.current);
            if (uiActiveRef.current) commitUi();
            const old = wsRef.current;
            wsRef.current = null;      // its close is no longer this hook's
            old?.close();
            connect(frontNow);
          },
          // Back in front, or back online: a reconnect waiting on its backoff is made now.
          woke: () => {
            if (reconnectTimerRef.current == null) return;
            clearTimeout(reconnectTimerRef.current);
            reconnectTimerRef.current = null;
            backoffRef.current = 1000;
            connect();
          },
        })
      : null;

    function connect(front = inFront()) {
      if (!mountedRef.current) return;
      frontNow = front;
      line.asked(front);
      const params = `?${traderTab ? 'tab=1&' : ''}front=${front ? 1 : 0}`;
      const ws = new WebSocket(`${WS_BASE_URL}/ws/ibkr/depth/${symKey}${params}`);
      wsRef.current = ws;
      watch?.opened();

      // The backoff resets when a socket that said 'subscribed' closes without an error -- never on
      // 'subscribed' itself: the backend sends it before IBKR answers, and IBKR's refusal (309) comes
      // after. Resetting there asked every 1.2 s (BKYI 232 refusals in 275 s, VLO 102, 2026-10-13).
      let refused = false;
      let subscribed = false;

      ws.onmessage = (e) => {
        countSocketMessage('depth', frameBytes(e.data));
        if (!mountedRef.current || ws !== wsRef.current) return;
        watch?.heard();
        speaks();
        try {
          const msg = JSON.parse(e.data as string);
          const msgSym = typeof msg.symbol === 'string' ? msg.symbol.toUpperCase() : null;
          if (msgSym != null && msgSym !== symKey) return;
          if (msg.type === 'subscribed' || msg.type === 'book' || msg.type === 'error') line.answered();
          if (msg.type === 'subscribed' || msg.type === 'book') line.served();

          if (msg.type === 'beat') {
            // ADR 045: the newest version as of the backend's `now` -- freshness only, never a render.
            noteBeat(symKey!, msg);
            noteHeatBeat(symKey!);
            const wait = firstBookWords(msg.first_book);
            if (wait !== firstBookWaitRef.current) {
              // The ladder says what IBKR has done with a request that has sent no book (#913); re-render on change only.
              firstBookWaitRef.current = wait;
              if (uiActiveRef.current) commitUi();
            }
            return;
          }
          if (msg.type === 'subscribed') {
            noteSubscribed(symKey!, msg.instance);
            firstBookWaitRef.current = null;
            subscribed = true;
            connectedRef.current = true;
            errorRef.current = null;
            if (uiActiveRef.current) commitUi();
          } else if (msg.type === 'book') {
            noteBookFrame(symKey!, msg);
            firstBookWaitRef.current = null;
            const book: DepthBook = { ...msg.data, symbol: symKey, seq: msg.seq, at: msg.at ?? null };
            if (shouldKeepPriorBook(book, bookRef.current)) {
              connectedRef.current = true;
              errorRef.current = null;
            } else {
              bookRef.current = book;
              connectedRef.current = true;
              l1FallbackRef.current = book.l1_fallback;
              errorRef.current = null;
            }
            // The heat map (ADR 061) keeps this tab's books over time, hidden tab or not.
            const kept = bookRef.current;
            if (kept) noteHeatBook(symKey!, kept.bids, kept.asks, kept.l1_fallback);
            if (uiActiveRef.current) commitUi();
          } else if (msg.type === 'book_watch') {
            // What left the book: a reset frame on every (re)connect, then each verdict once.
            watchRef.current = applyBookWatchFrame(watchRef.current, msg.data, Date.now());
            // The heat map (ADR 061) keeps the same verdicts for its whole window.
            noteHeatWatch(symKey!, msg.data);
            if (uiActiveRef.current) commitUi();
          } else if (msg.type === 'luld') {
            // The LULD bands (ADR 047): sent when they change, and every few seconds.
            luldRef.current = readLuldFrame(msg.data, symKey!);
            if (uiActiveRef.current) commitUi();
          } else if (msg.type === 'error' && msg.lane != null && typeof msg.lane === 'object') {
            // No lane is on this stock (ADR 071): this book is no longer live; the socket closes next.
            line.wait(msg);
            noteHeatLine(symKey!, 'lane', line.waiting?.plain ?? '');
            bookRef.current = null;
            watchRef.current = null;
            luldRef.current = null;
            connectedRef.current = false;
            errorRef.current = null;
            // No Level 2: orders on this symbol lock with the lane's words until a book arrives (#913).
            noteRefused(symKey!, line.waiting?.plain ?? 'No lane is on this stock');
            if (uiActiveRef.current) commitUi();
          } else if (msg.type === 'error') {
            refused = true;
            connectedRef.current = false;
            const why = typeof msg.message === 'string' ? msg.message : 'Depth error';
            errorRef.current = why;
            // No Level 2: orders on this symbol lock with IBKR's reason until a book arrives (#913).
            noteRefused(symKey!, why);
            noteHeatLine(symKey!, 'error', why);
            if (uiActiveRef.current) commitUi();
          }
        } catch {
          // ignore parse errors
        }
      };

      // Do not flip connected=false on onerror alone -- browsers often fire
      // onerror immediately before onclose, and that alone was enough to swap
      // a healthy ladder for "Connecting depth…" for a frame.
      ws.onclose = () => {
        if (!mountedRef.current || ws !== wsRef.current) return;
        watch?.closed();
        connectedRef.current = false;
        // Waiting for a lane: never by the backoff -- the operator brings it, or a lane comes to the stock.
        const waiting = line.closed();
        if (uiActiveRef.current) commitUi();
        if (waiting) return;
        if (subscribed && !refused) backoffRef.current = 1000;   // a line that worked dropped: ask again soon
        const ceiling = refused ? IBKR_DEPTH_REFUSED_RETRY_MAX_MS : IBKR_DEPTH_RETRY_MAX_MS;
        const delay = Math.min(backoffRef.current, ceiling);
        backoffRef.current = Math.min(delay * 2, ceiling);
        reconnectTimerRef.current = setTimeout(() => {
          // Fired: nothing is pending any more, so a wake after this must not open a second socket.
          reconnectTimerRef.current = null;
          connect();
        }, delay);
      };
    }

    connect();

    return () => {
      mountedRef.current = false;
      watch?.dispose();
      if (quietSinceRef.current != null) noteLinkQuiet(symKey, LINK_PANE_DEPTH, null);
      forgetBook(symKey);
      line.dispose();
      if (lineRef.current === line) lineRef.current = null;
      if (reconnectTimerRef.current != null) {
        clearTimeout(reconnectTimerRef.current);
        reconnectTimerRef.current = null;
      }
      const ws = wsRef.current;
      wsRef.current = null;
      ws?.close();
    };
  }, [symbol, traderTab, watchLink]);

  return state;
}
