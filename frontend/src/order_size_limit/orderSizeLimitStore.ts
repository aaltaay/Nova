/**
 * Your order size limit as this window last read or saved it (ADR 064), shared by its two readers: the Order size
 * limit box, which writes it, and the You column of Settings > Loss limits (ADR 072 decision 7), which only shows
 * it. One value, so the column never says a limit the box below it has just changed.
 */
import { useEffect, useSyncExternalStore } from 'react';
import { fetchOrderSizeLimit, type OrderSizeLimitSettings } from './orderSizeLimitApi';

let current: OrderSizeLimitSettings | null = null;
let reading = false;
const listeners = new Set<() => void>();

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

const snapshot = (): OrderSizeLimitSettings | null => current;

/** The box read or saved it: every reader in this window sees the same answer. */
export function publishOrderSizeLimit(settings: OrderSizeLimitSettings): void {
  current = settings;
  listeners.forEach(listener => listener());
}

/**
 * The setting as last read or saved, or null until the first answer. With nothing read yet it asks once; a read
 * that fails leaves it null, and the box itself says why.
 */
export function useOrderSizeLimitSettings(): OrderSizeLimitSettings | null {
  const settings = useSyncExternalStore(subscribe, snapshot, snapshot);
  useEffect(() => {
    if (current !== null || reading) return;
    reading = true;
    fetchOrderSizeLimit()
      .then(view => {
        if (current === null) publishOrderSizeLimit(view.settings);
      })
      .catch((err: unknown) => {
        console.warn('[nova] the order size limit could not be read for Settings > Loss limits', err);
      })
      .finally(() => {
        reading = false;
      });
  }, []);
  return settings;
}

export function resetOrderSizeLimitStoreForTests(): void {
  current = null;
  reading = false;
  listeners.clear();
}
