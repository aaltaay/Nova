/**
 * The daily loss limit's words (ADR 056, ADR 072): the Settings page -- the account line and one column per trader
 * (approved mockup brain-switches v1, section 4) --, its hover tips and the desk's notices.
 */

export const LOSS_LIMIT_NAV_LABEL = 'Loss limits';
export const LOSS_LIMIT_API_PATH = '/api/loss-limit';
export const LOSS_LIMIT_POLL_MS = 3000;
/** A warning or trip older than this is not announced (the Settings page and the Orders table still say it). */
export const LOSS_LIMIT_NOTICE_MAX_AGE_SEC = 600;
/** A trip whose Auto sell is still selling waits this long for the answer before it is said without it. */
export const LOSS_LIMIT_SELL_WAIT_SEC = 30;

export const LOSS_LIMIT_DAILY_LABEL = 'Daily loss limit';
/** Beside the account's box: whose line it is. */
export const LOSS_LIMIT_ACCOUNT_NOTE = 'the whole account';
/** A trader's daily loss limit left empty: no line of its own. */
export const LOSS_LIMIT_OFF_PLACEHOLDER = 'off';
export const LOSS_LIMIT_WARN_LABEL = 'Warn me';
export const LOSS_LIMIT_NO_NEW_BUYS_LABEL = 'No new buys';
export const LOSS_LIMIT_AUTO_SELL_LABEL = 'Auto sell';
export const LOSS_LIMIT_AUTO_SELL_NOTE = "sell what's held";

export const LOSS_LIMIT_DAILY_TIP =
  "The whole account: it stops everyone. Counts only trades opened today, yours, Claude's and the brain's: what " +
  'was lost on the ones closed, what the open ones are down right now, and commissions. Anything held before today ' +
  'never counts. It has to stay past the limit for 10 seconds. Starts over at 04:00 ET on the next trading day: a ' +
  'Friday holds through the weekend. Live, Paper and Sim are each counted on their own.';
export const LOSS_LIMIT_WARN_TIP = 'A voice line and a notice at 80% of each line.';
export const LOSS_LIMIT_NO_NEW_BUYS_TIP =
  'At a line, new buys are refused until 04:00 ET on the next trading day: the daily loss limit stops everyone, ' +
  "your own line only you. Claude's and the brain's own line always stops that trader, checked or not: it is its " +
  'day stop. Selling, Flatten and KILL still work. Raise the limit or uncheck this to buy again.';
export const LOSS_LIMIT_AUTO_SELL_TIP =
  'At a line, Nova sells what that line opened today, at market: the daily loss limit every position, your line ' +
  "your shares, Claude's line Claude's, the brain's line the brain's. Positions from before today are never sold.";

export const LOSS_LIMIT_BUSY_READING = 'Reading the loss limit…';
export const LOSS_LIMIT_BUSY_SAVING = 'Saving the loss limit…';
export const LOSS_LIMIT_SAVE_FAILED = 'The loss limit was not saved';
export const LOSS_LIMIT_READ_FAILED = 'Nova could not read the loss limit';
export const LOSS_LIMIT_WHOLE_DOLLARS = 'Whole dollars, $10 to $1,000,000';
export const LOSS_LIMIT_WHOLE_DOLLARS_OR_OFF = 'Whole dollars, $10 to $1,000,000, or empty for no line';
