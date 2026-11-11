// Hand-rolled runtime validators for the editor-backend responses we depend
// on most (run records and run lists, object_info, host and HPC status, and
// the runtime-artifact endpoints). The goal is not to ship a full Zod-style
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

function isObject(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}

function requireString(value: unknown, path: string): string {
  if (typeof value !== 'string') throw new ApiValidationError(path, 'string', value);
  return value;
}

function optionalString(value: unknown, path: string): string | undefined {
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

function requireObject(value: unknown, path: string): Record<string, unknown> {
  if (!isObject(value)) throw new ApiValidationError(path, 'object', value);
  return value;
}

function requireArray(value: unknown, path: string): unknown[] {
  if (!Array.isArray(value)) throw new ApiValidationError(path, 'array', value);
  return value;
}

function requireBoolean(value: unknown, path: string): boolean {
  if (typeof value !== 'boolean') throw new ApiValidationError(path, 'boolean', value);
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
// Host-status validator. The HostPrerequisitesBanner trusts the shape pretty
// directly; we only coerce missing booleans to false rather than crashing.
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
// HPC-status validator. The endpoint can return either { status: 'on'|'off' }
// or { connected: bool } — the topbar treats both as equivalent.
// ---------------------------------------------------------------------------

export interface ValidatedHpcStatus {
  status?: 'on' | 'off' | 'error';
  connected?: boolean;
}

export function validateHpcStatus(value: unknown): ValidatedHpcStatus {
  const obj = requireObject(value, 'hpc_status');
  const rawStatus = obj.status;
  const status = typeof rawStatus === 'string'
    && (rawStatus === 'on' || rawStatus === 'off' || rawStatus === 'error')
    ? rawStatus
    : undefined;
  return {
    status,
    connected: typeof obj.connected === 'boolean' ? obj.connected : undefined,
  };
}

export const safeValidateHpcStatus = (value: unknown): ValidationResult<ValidatedHpcStatus> =>
  safe(() => validateHpcStatus(value));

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

// ---------------------------------------------------------------------------
// Runtime-artifact validators. These endpoints power the runtime artifacts
// panel; top-level contracts must be stable, but malformed individual records
// should not blank the whole panel.
// ---------------------------------------------------------------------------

export type RuntimeArtifactRecord = Record<string, unknown>;

export interface ValidatedCheckpointManifestResponse {
  exists: boolean;
  manifest_path: string;
  manifest: Record<string, unknown>;
  resume_manifest_supported?: boolean;
  resume_supported?: boolean;
  resume_note?: string;
}

export interface ValidatedResolveCheckpointResponse {
  found: boolean;
  manifest_path: string;
  checkpoint: RuntimeArtifactRecord | null;
  resume_manifest_supported?: boolean;
  resume_supported?: boolean;
  resume_note?: string;
}

export interface ValidatedPauseRequestsResponse {
  pause_requests_dir: string;
  pause_requests: RuntimeArtifactRecord[];
  count: number;
  errors: Record<string, string>[];
  review_decision_supported?: boolean;
  engine_pause_supported?: boolean;
  pause_note?: string;
}

export interface ValidatedResolvePauseRequestResponse {
  pause_request: RuntimeArtifactRecord;
}

export interface ValidatedWorkflowTriggersResponse {
  trigger_dir: string;
  triggers: RuntimeArtifactRecord[];
  count: number;
  errors: Record<string, string>[];
  scheduler_runner_contract_supported?: boolean;
  file_watch_runner_contract_supported?: boolean;
  durable_scheduler_supported?: boolean;
  polling_file_watcher_supported?: boolean;
  run_submission_supported?: boolean;
  workflow_trigger_note?: string;
}

export interface ValidatedWorkflowTriggerEvaluationResponse {
  trigger_dir?: string;
  due_schedule_triggers: RuntimeArtifactRecord[];
  due_schedule_count: number;
  due_file_watch_triggers: RuntimeArtifactRecord[];
  due_file_watch_count: number;
  submitted_runs: RuntimeArtifactRecord[];
  submitted_run_count: number;
  errors: Record<string, string>[];
  scheduler_runner_contract_supported?: boolean;
  file_watch_runner_contract_supported?: boolean;
  durable_scheduler_supported?: boolean;
  polling_file_watcher_supported?: boolean;
  run_submission_supported?: boolean;
  workflow_trigger_note?: string;
}

function optionalBoolean(value: unknown, path: string): boolean | undefined {
  if (value === undefined || value === null) return undefined;
  if (typeof value !== 'boolean') throw new ApiValidationError(path, 'boolean | undefined', value);
  return value;
}

function objectList(value: unknown, path: string): RuntimeArtifactRecord[] {
  return requireArray(value, path)
    .filter((item): item is RuntimeArtifactRecord => isObject(item))
    .map(item => ({ ...item }));
}

function stringRecordList(value: unknown, path: string): Record<string, string>[] {
  return requireArray(value, path).flatMap((item): Record<string, string>[] => {
    if (!isObject(item)) return [];
    const out: Record<string, string> = {};
    for (const [key, raw] of Object.entries(item)) {
      if (typeof raw === 'string') out[key] = raw;
    }
    return Object.keys(out).length > 0 ? [out] : [];
  });
}

export function validateCheckpointManifestResponse(value: unknown): ValidatedCheckpointManifestResponse {
  const obj = requireObject(value, 'checkpoint_manifest');
  return {
    exists: requireBoolean(obj.exists, 'checkpoint_manifest.exists'),
    manifest_path: requireString(obj.manifest_path, 'checkpoint_manifest.manifest_path'),
    manifest: requireObject(obj.manifest, 'checkpoint_manifest.manifest'),
    resume_manifest_supported: optionalBoolean(
      obj.resume_manifest_supported,
      'checkpoint_manifest.resume_manifest_supported',
    ),
    resume_supported: optionalBoolean(obj.resume_supported, 'checkpoint_manifest.resume_supported'),
    resume_note: optionalString(obj.resume_note, 'checkpoint_manifest.resume_note'),
  };
}

export function validateResolveCheckpointResponse(value: unknown): ValidatedResolveCheckpointResponse {
  const obj = requireObject(value, 'resolve_checkpoint');
  const rawCheckpoint = obj.checkpoint;
  const checkpoint = rawCheckpoint === null
    ? null
    : requireObject(rawCheckpoint, 'resolve_checkpoint.checkpoint');
  return {
    found: requireBoolean(obj.found, 'resolve_checkpoint.found'),
    manifest_path: requireString(obj.manifest_path, 'resolve_checkpoint.manifest_path'),
    checkpoint,
    resume_manifest_supported: optionalBoolean(
      obj.resume_manifest_supported,
      'resolve_checkpoint.resume_manifest_supported',
    ),
    resume_supported: optionalBoolean(obj.resume_supported, 'resolve_checkpoint.resume_supported'),
    resume_note: optionalString(obj.resume_note, 'resolve_checkpoint.resume_note'),
  };
}

export function validatePauseRequestsResponse(value: unknown): ValidatedPauseRequestsResponse {
  const obj = requireObject(value, 'pause_requests');
  const pauseRequests = objectList(obj.pause_requests, 'pause_requests.pause_requests');
  return {
    pause_requests_dir: requireString(obj.pause_requests_dir, 'pause_requests.pause_requests_dir'),
    pause_requests: pauseRequests,
    count: pauseRequests.length,
    errors: stringRecordList(obj.errors, 'pause_requests.errors'),
    review_decision_supported: optionalBoolean(
      obj.review_decision_supported,
      'pause_requests.review_decision_supported',
    ),
    engine_pause_supported: optionalBoolean(obj.engine_pause_supported, 'pause_requests.engine_pause_supported'),
    pause_note: optionalString(obj.pause_note, 'pause_requests.pause_note'),
  };
}

export function validateResolvePauseRequestResponse(value: unknown): ValidatedResolvePauseRequestResponse {
  const obj = requireObject(value, 'resolve_pause_request');
  return {
    pause_request: requireObject(obj.pause_request, 'resolve_pause_request.pause_request'),
  };
}

export function validateWorkflowTriggersResponse(value: unknown): ValidatedWorkflowTriggersResponse {
  const obj = requireObject(value, 'workflow_triggers');
  const triggers = objectList(obj.triggers, 'workflow_triggers.triggers');
  return {
    trigger_dir: requireString(obj.trigger_dir, 'workflow_triggers.trigger_dir'),
    triggers,
    count: triggers.length,
    errors: stringRecordList(obj.errors, 'workflow_triggers.errors'),
    scheduler_runner_contract_supported: optionalBoolean(
      obj.scheduler_runner_contract_supported,
      'workflow_triggers.scheduler_runner_contract_supported',
    ),
    file_watch_runner_contract_supported: optionalBoolean(
      obj.file_watch_runner_contract_supported,
      'workflow_triggers.file_watch_runner_contract_supported',
    ),
    durable_scheduler_supported: optionalBoolean(
      obj.durable_scheduler_supported,
      'workflow_triggers.durable_scheduler_supported',
    ),
    polling_file_watcher_supported: optionalBoolean(
      obj.polling_file_watcher_supported,
      'workflow_triggers.polling_file_watcher_supported',
    ),
    run_submission_supported: optionalBoolean(obj.run_submission_supported, 'workflow_triggers.run_submission_supported'),
    workflow_trigger_note: optionalString(obj.workflow_trigger_note, 'workflow_triggers.workflow_trigger_note'),
  };
}

export function validateWorkflowTriggerEvaluationResponse(
  value: unknown,
): ValidatedWorkflowTriggerEvaluationResponse {
  const obj = requireObject(value, 'workflow_trigger_evaluation');
  const dueScheduleTriggers = objectList(
    obj.due_schedule_triggers,
    'workflow_trigger_evaluation.due_schedule_triggers',
  );
  const dueFileWatchTriggers = objectList(
    obj.due_file_watch_triggers,
    'workflow_trigger_evaluation.due_file_watch_triggers',
  );
  const submittedRuns = objectList(obj.submitted_runs, 'workflow_trigger_evaluation.submitted_runs');
  return {
    trigger_dir: optionalString(obj.trigger_dir, 'workflow_trigger_evaluation.trigger_dir'),
    due_schedule_triggers: dueScheduleTriggers,
    due_schedule_count: dueScheduleTriggers.length,
    due_file_watch_triggers: dueFileWatchTriggers,
    due_file_watch_count: dueFileWatchTriggers.length,
    submitted_runs: submittedRuns,
    submitted_run_count: submittedRuns.filter(run => run.status === 'submitted').length,
    errors: stringRecordList(obj.errors, 'workflow_trigger_evaluation.errors'),
    scheduler_runner_contract_supported: optionalBoolean(
      obj.scheduler_runner_contract_supported,
      'workflow_trigger_evaluation.scheduler_runner_contract_supported',
    ),
    file_watch_runner_contract_supported: optionalBoolean(
      obj.file_watch_runner_contract_supported,
      'workflow_trigger_evaluation.file_watch_runner_contract_supported',
    ),
    durable_scheduler_supported: optionalBoolean(
      obj.durable_scheduler_supported,
      'workflow_trigger_evaluation.durable_scheduler_supported',
    ),
    polling_file_watcher_supported: optionalBoolean(
      obj.polling_file_watcher_supported,
      'workflow_trigger_evaluation.polling_file_watcher_supported',
    ),
    run_submission_supported: optionalBoolean(
      obj.run_submission_supported,
      'workflow_trigger_evaluation.run_submission_supported',
    ),
    workflow_trigger_note: optionalString(
      obj.workflow_trigger_note,
      'workflow_trigger_evaluation.workflow_trigger_note',
    ),
  };
}
