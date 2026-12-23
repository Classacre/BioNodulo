// Hand-rolled runtime validators for the editor-backend responses we depend
// on most (run records and run lists, object_info and host status; the
// runtime-artifact endpoints are in runtimeArtifactValidators.ts, which loads
// with their panel). The goal is not to ship a full Zod-style
// DSL — the goal is to fail loudly with an actionable message when the
// backend returns something the client wasn't expecting, rather than letting
// the bad shape propagate as `undefined`s into the UI.
//
// We keep this dependency-free: the backend publishes no response schema to
// generate from, and the subset below is small enough to maintain by hand.
//
// Convention:
//   - `validateX(value)` throws `ApiValidationError` on shape mismatch.
//   - `safeValidateX(value)` returns `{ ok: true, value } | { ok: false, error }`.
//   - Validators are *permissive* about extra fields — we only enforce the
//     subset the UI relies on — so an additive backend change won't break
//     the frontend.

export class ApiValidationError extends Error {
  readonly path: string;
  readonly received: unknown;

  constructor(path: string, expected: string, received: unknown) {
    super(`API validation failed at ${path}: expected ${expected}, got ${describe(received)}`);
    this.name = 'ApiValidationError';
    this.path = path;
    this.received = received;
  }
}

function describe(value: unknown): string {
  if (value === null) return 'null';
  if (Array.isArray(value)) return `array(length=${value.length})`;
  return typeof value;
}

export function isObject(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}

export function requireString(value: unknown, path: string): string {
  if (typeof value !== 'string') throw new ApiValidationError(path, 'string', value);
  return value;
}

export function optionalString(value: unknown, path: string): string | undefined {
  if (value === undefined || value === null) return undefined;
  if (typeof value !== 'string') throw new ApiValidationError(path, 'string | undefined', value);
  return value;
}

function optionalTimestamp(value: unknown, path: string): string | undefined {
  if (value === undefined || value === null) return undefined;
  if (typeof value === 'string') return value;
  if (typeof value === 'number' && Number.isFinite(value)) {
    return new Date(value * 1000).toISOString();
  }
  throw new ApiValidationError(path, 'string | unix timestamp | undefined', value);
}

export function requireObject(value: unknown, path: string): Record<string, unknown> {
  if (!isObject(value)) throw new ApiValidationError(path, 'object', value);
  return value;
}

export function requireArray(value: unknown, path: string): unknown[] {
  if (!Array.isArray(value)) throw new ApiValidationError(path, 'array', value);
  return value;
}

function stringArray(value: unknown, path: string): string[] {
  if (value === undefined || value === null) return [];
  return requireArray(value, path).filter((item): item is string => typeof item === 'string');
}

// ---------------------------------------------------------------------------
// Run record validator. The frontend depends heavily on `run_id` + `status`;
// other fields are optional / defaulted.
// ---------------------------------------------------------------------------

export interface ValidatedRunRecord {
  run_id: string;
  status: string;
  /** The id of the workflow the run was submitted from, when it had one. */
  workflow_id?: string;
  workflow_name?: string;
  node_statuses: unknown[];
  execution_plan: string[];
  artifacts: Record<string, unknown>;
  previews: Record<string, unknown>;
  start_time?: string;
  end_time?: string;
  error?: string;
}

function normalizeRunStatus(status: string): string {
  return status === 'failed' ? 'error' : status;
}

export function validateRunRecord(value: unknown, path = 'run'): ValidatedRunRecord {
  const obj = requireObject(value, path);
  return {
    run_id: requireString(obj.run_id, `${path}.run_id`),
    status: normalizeRunStatus(requireString(obj.status, `${path}.status`)),
    workflow_id: optionalString(obj.workflow_id, `${path}.workflow_id`) || undefined,
    workflow_name: optionalString(obj.workflow_name, `${path}.workflow_name`),
    node_statuses: Array.isArray(obj.node_statuses) ? obj.node_statuses : [],
    execution_plan: stringArray(obj.execution_plan, `${path}.execution_plan`),
    artifacts: isObject(obj.artifacts) ? obj.artifacts : {},
    previews: isObject(obj.previews) ? obj.previews : {},
    start_time: optionalTimestamp(obj.start_time, `${path}.start_time`)
      ?? optionalTimestamp(obj.started_at, `${path}.started_at`),
    end_time: optionalTimestamp(obj.end_time, `${path}.end_time`)
      ?? optionalTimestamp(obj.finished_at, `${path}.finished_at`),
    error: optionalString(obj.error, `${path}.error`),
  };
}

// ---------------------------------------------------------------------------
// Object-info validator. The object_info endpoint is the largest payload we
// fetch and the most prone to backend shape drift, so we only enforce that
// each key maps to an object — the per-node normalisation already happens in
// `useObjectInfo`.
// ---------------------------------------------------------------------------

export function validateObjectInfo(value: unknown): Record<string, Record<string, unknown>> {
  const obj = requireObject(value, 'object_info');
  const result: Record<string, Record<string, unknown>> = {};
  for (const [key, raw] of Object.entries(obj)) {
    if (isObject(raw)) result[key] = raw;
    // else: silently drop. We don't want a single bad entry to break the panel.
  }
  return result;
}

// ---------------------------------------------------------------------------
// Safe-validator wrappers. Use these from API hooks that should degrade
// gracefully (eg fall back to cached data) instead of throwing.
// ---------------------------------------------------------------------------

export type ValidationResult<T> =
  | { ok: true; value: T }
  | { ok: false; error: ApiValidationError };

function safe<T>(fn: () => T): ValidationResult<T> {
  try {
    return { ok: true, value: fn() };
  } catch (err) {
    if (err instanceof ApiValidationError) return { ok: false, error: err };
    throw err;
  }
}

export const safeValidateRunRecord = (value: unknown): ValidationResult<ValidatedRunRecord> =>
  safe(() => validateRunRecord(value));

export const safeValidateObjectInfo = (value: unknown): ValidationResult<Record<string, Record<string, unknown>>> =>
  safe(() => validateObjectInfo(value));

// ---------------------------------------------------------------------------
// Host-status validator. The issue list trusts the shape pretty directly; we
// only coerce missing booleans to false rather than crashing.
// ---------------------------------------------------------------------------

export interface ValidatedHostStatus {
  ready: boolean;
  checks: Record<string, unknown>;
  missing_required: string[];
  missing_optional: string[];
  message: string;
}

export function validateHostStatus(value: unknown): ValidatedHostStatus {
  const obj = requireObject(value, 'host_status');
  return {
    ready: typeof obj.ready === 'boolean' ? obj.ready : false,
    checks: isObject(obj.checks) ? obj.checks : {},
    missing_required: Array.isArray(obj.missing_required)
      ? obj.missing_required.filter((x): x is string => typeof x === 'string')
      : [],
    missing_optional: Array.isArray(obj.missing_optional)
      ? obj.missing_optional.filter((x): x is string => typeof x === 'string')
      : [],
    message: typeof obj.message === 'string' ? obj.message : '',
  };
}

export const safeValidateHostStatus = (value: unknown): ValidationResult<ValidatedHostStatus> =>
  safe(() => validateHostStatus(value));

// ---------------------------------------------------------------------------
// Runs list validator. The engine's /queue returns { pending, running } and
// /history returns { history }. Normalize both here so callers do not
// duplicate shape handling.
// ---------------------------------------------------------------------------

export function validateRunsList(value: unknown): ValidatedRunRecord[] {
  const raw = (() => {
    if (!isObject(value)) {
      throw new ApiValidationError('runs_list', '{ pending/running } or { history }', value);
    }
    if ('history' in value) return requireArray(value.history, 'runs_list.history');
    if ('pending' in value || 'running' in value) {
      const pending = value.pending === undefined ? [] : requireArray(value.pending, 'runs_list.pending');
      const running = value.running === undefined ? [] : requireArray(value.running, 'runs_list.running');
      return [...pending, ...running];
    }
    throw new ApiValidationError('runs_list', '{ pending/running } or { history }', value);
  })();
  const out: ValidatedRunRecord[] = [];
  for (let i = 0; i < raw.length; i++) {
    try {
      out.push(validateRunRecord(raw[i], `runs_list[${i}]`));
    } catch {
      // Skip individual bad rows rather than failing the whole list.
    }
  }
  return out;
}

export const safeValidateRunsList = (value: unknown): ValidationResult<ValidatedRunRecord[]> =>
  safe(() => validateRunsList(value));
