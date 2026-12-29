// Structured error logging for the frontend.
//
// Replaces silent `catch { /* offline */ }` patterns with a single
// observable hook so we can see — in DevTools and in the opt-in telemetry
// trail — *which* feature swallowed *which* error.
//
// Usage:
//   import { logError } from '../state/logging';
//   try { ... } catch (err) {
//     logError('run.cancel', err);
//     // existing fallback behavior
//   }
//
// Conventions
// -----------
// `scope` is a flat dotted string like `auth.refresh`, `panels.dock.persist`,
// `run.cancel`. Keep it short and stable so the telemetry export can be
// grepped by scope. No central enum on purpose — that would require touching
// this file on every site.

import { logTelemetry } from './telemetry';

function errorMessage(err: unknown): string {
  if (err instanceof Error) return err.message;
  if (typeof err === 'string') return err;
  try {
    return JSON.stringify(err);
  } catch {
    return String(err);
  }
}

/**
 * Record a swallowed error.
 *
 * The error always goes to `console.error` (visible in DevTools); when the
 * user has opted into telemetry it is also added to that event trail, so the
 * Settings export shows the errors that preceded a bug report.
 */
export function logError(scope: string, err: unknown): void {
  console.error(`[${scope}]`, err);
  logTelemetry('error', { scope, message: errorMessage(err) });
}
