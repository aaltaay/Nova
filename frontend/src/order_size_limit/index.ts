/** Your order size limit's public face (ADR 064): its box in Settings > Loss limits, and the setting as last read. */
export { OrderSizeLimitSection } from './OrderSizeLimitSection';
export { useOrderSizeLimitSettings } from './orderSizeLimitStore';
export type { OrderSizeLimitField, OrderSizeLimitSettings } from './orderSizeLimitApi';
