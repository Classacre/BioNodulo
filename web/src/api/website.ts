// Website (cloud platform) API client: workflows the team saved, cloud runs,
// files and the account. The shapes of every request and answer are the
// contract's (contract/index.ts); where a request goes and how it says who
// sends it is decided by api/session.ts.
import type {
  ApiEnvelope,
  CloudMissingFile,
  CollabToken,
  Credits,
  Me,
  PresignResponse,
  RunCancelled,
  RunCompute,
  RunEvent,
  RunEventPage,
  RunInputs,
  RunSnapshot,
  RunSubmit,
  RunSubmitted,
  RunSummary,
  Workflow as WorkflowDocument,
  WorkflowCreate,
  WorkflowRow,
  WorkflowSaved,
  WorkflowSummary,
  WorkflowWrite,
} from '@bionodulo/contract';
import type { Workflow } from '../types';
import type { AuditFlags } from '../features/auditLog/saveMarks';
import { cloudAccount, pauseAccountRenewal, renewAccountToken } from '../auth/authStorage';
import { ROOM_PROTOCOL } from '../collab/config';
import i18n from '../i18n';
import { framesFromLegacyGroups } from '../features/workflow/legacyGroups';
import { parseCloudRunContext } from '../utils/cloudRunStatus';
import { getMcpRuntime } from '../mcp/runtime';
import { sendWithAuthRetry } from './client';
import { getCloudSession, websiteApiBase } from './session';

export const CLOUD_RUN_SUBMISSION_TIMEOUT_MS = 180_000;
export class CloudRunSubmissionError extends Error {
  /**
   * `workflowId`: the cloud workflow the request submitted, where a run it started would be listed.
   * `status`: the HTTP status of a refusal (409 when the workflow is not at the revision the run named).
   * `missingFiles`: the files the cloud machine does not have, when the run was refused for them.
   */
  constructor(
    message: string, readonly outcomeUnknown: boolean, readonly workflowId?: string, readonly status?: number,
    readonly missingFiles?: readonly CloudMissingFile[],
  ) {
    super(message);
    this.name = 'CloudRunSubmissionError';
  }
}

/** The website started the run, and by the time its answer came the editor was in another account or team. */
export class FormerAccountRunError extends Error {}

/** The request was not sent, or its 401 is no refusal: the token has to be renewed, and the sign-in provider does not answer. */
export class RenewalUnreachableError extends TypeError {}

/** Bound run admission only. Aborting a response never proves no run exists. */
async function submitRunRequest(workflowId: string, body: RunSubmit & Audited): Promise<RunSubmitted> {
  const controller = new AbortController();
  let deadline: ReturnType<typeof setTimeout> | undefined;
  const request = (async () => {
    const response = await websiteRequest('/runs', { method: 'POST', body: JSON.stringify(body), signal: controller.signal });
    const answer = await response.json().catch(() => null) as ApiEnvelope<RunSubmitted> | null;
    if (!response.ok || !answer?.success) {
      const missing = (answer?.details as { missing_files?: CloudMissingFile[] } | null | undefined)?.missing_files;
      throw new CloudRunSubmissionError(
        answer?.error || `Cloud run submission failed (${response.status})`, response.status >= 500 || response.ok, workflowId,
        response.status, Array.isArray(missing) ? missing : undefined,
      );
    }
    if (!answer.data || typeof answer.data.runId !== 'string' || !answer.data.runId) {
      throw new CloudRunSubmissionError('The cloud service returned an incomplete submission response.', true, workflowId);
    }
    return answer.data;
  })();
  try {
    // The race also bounds an MCP host call whose transport cannot be aborted.
    // Promise.race observes late rejection; neither late response can resubmit.
    return await Promise.race([request, new Promise<never>((_, reject) => {
      deadline = setTimeout(() => {
        reject(new CloudRunSubmissionError('The cloud run submission response timed out after 180 seconds.', true, workflowId));
        controller.abort();
      }, CLOUD_RUN_SUBMISSION_TIMEOUT_MS);
    })]);
  } catch (error) {
    // Without a sign-in the website started nothing.
    if (error instanceof CloudRunSubmissionError || error instanceof RenewalUnreachableError) throw error;
    throw new CloudRunSubmissionError(error instanceof Error ? error.message : String(error), true, workflowId);
  } finally {
    clearTimeout(deadline);
  }
}

/** A website API failure that keeps the HTTP status (for example 404 for a deleted row). */
export class WebsiteApiError extends Error {
  /** `retryAfterMs`: how long a refusal for now asks the caller to wait, when it says. */
  constructor(message: string, readonly status: number, readonly retryAfterMs?: number) {
    super(message);
    this.name = 'WebsiteApiError';
  }
}

/** A request to a route that answers in the envelope; resolves to its `data`. */
export async function call<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await websiteRequest(path, init);
  const body = (await res.json().catch(() => null)) as ApiEnvelope<T> | null;
  if (!res.ok || !body?.success) {
    throw new WebsiteApiError(body?.error || `Website API ${path} failed (${res.status})`, res.status, retryAfterMs(res.headers.get('Retry-After')));
  }
  return body.data as T;
}

/**
 * A request to the website, sent the way api/session.ts decides; the answer as
 * it came. In the desktop app only a cloud account asks: for anybody else the
 * answer is the website's 401, given here without a request.
 */
export async function websiteRequest(path: string, init: RequestInit = {}): Promise<Response> {
  const session = getCloudSession();
  const host = session.kind === 'none' ? getMcpRuntime() : undefined;
  if (host) return host.request('website', path, init);
  const bearer = session.kind === 'bearer';
  let credential = await session.authHeader();
  const send = () => fetch(`${websiteApiBase()}${path}`, {
    ...init,
    headers: {
      'Content-Type': 'application/json',
      ...credential,
      ...(init.headers as Record<string, string> | undefined),
    },
    credentials: bearer ? 'omit' : 'include',
    // A redirect would carry the token on to wherever it leads.
    ...(bearer ? { redirect: 'error' as const } : {}),
  });
  if (!bearer) return send();

  if (!credential.Authorization) {
    // The token's own time is over, or nobody is signed in.
    if (await renewAccountToken() === 'unreachable') throw new RenewalUnreachableError(i18n.t('errors.network'));
    credential = await session.authHeader();
    if (!credential.Authorization) {
      return new Response(JSON.stringify({ success: false, error: i18n.t('console.actions.cloudSignInRequired') }), { status: 401 });
    }
  }
  const account = cloudAccount()?.id;
  let resent = false;
  let unreachable = false;
  const response = await sendWithAuthRetry(send, false, async () => {
    const refused = credential.Authorization;
    let next = await session.authHeader();
    // Another request, or another window, may have renewed it since.
    const same = next.Authorization === refused;
    // Without one it ran out on the way, which is no refusal of a good token.
    if (same || !next.Authorization) {
      const renewal = await renewAccountToken(same);
      if (renewal === 'renewed') next = await session.authHeader();
      unreachable = renewal === 'unreachable';
    }
    // Nothing newer to try, or somebody else is signed in by now: not theirs to send.
    if (!next.Authorization || next.Authorization === refused || cloudAccount()?.id !== account) return null;
    credential = next;
    resent = true;
    return next.Authorization;
  });
  if (unreachable) throw new RenewalUnreachableError(i18n.t('errors.network'));
  if (resent && response.status === 401) pauseAccountRenewal();
  return response;
}

/** Raw bytes from the authenticated, bounded, checksum-verifying preview proxy. */
export async function getCloudOutputPreview(runId: string, key: string, signal: AbortSignal, teamId: string): Promise<Blob> {
  // The current MCP bridge serializes JSON/text, not binary bodies. Keep its
  // existing Download flow instead of silently corrupting image bytes.
  if (getMcpRuntime()) throw new Error('Preview is available in the cloud website. Download this output to view it here.');
  const response = await websiteRequest(`/runs/${encodeURIComponent(runId)}/outputs/preview?key=${encodeURIComponent(key)}`, { signal, headers: { 'x-team-id': teamId } });
  if (!response.ok) {
    const error = await response.json().catch(() => null) as { error?: string } | null;
    throw new WebsiteApiError(error?.error || `Preview unavailable (${response.status}). Download the output instead.`, response.status,
      retryAfterMs(response.headers.get('Retry-After')));
  }
  const content = await response.blob();
  if (content.size > 2 * 1024 * 1024) throw new Error('This output is too large to preview. Download it instead.');
  return content;
}

/** List the team's saved workflows (no definitions). */
export function listCloudWorkflows(): Promise<WorkflowSummary[]> {
  return call<WorkflowSummary[]>('/workflows');
}

/** Fetch a workflow row (with its definition) and map it to the editor shape. */
export async function getCloudWorkflow(id: string): Promise<Workflow> {
  const row = await call<WorkflowRow>(`/workflows/${id}`);
  return rowToWorkflow(row);
}

/** Where a workflow and the team's runs are, without reading them: the workflow's revision, and when the newest run was created. */
export function getWorkflowPulse(id: string): Promise<{ updatedAt: string; lastRunAt: string | null }> {
  return call(`/workflows/${id}/pulse`, { signal: AbortSignal.timeout(CLOUD_RUN_SNAPSHOT_TIMEOUT_MS) });
}

/** Create a new empty workflow row. The POST returns the full row, so this
 * resolves straight to the editor-shaped workflow — callers must not re-GET
 * it (that second round trip is what made new tabs feel slow). */
export interface CloudWriteContext {
  expectedUserId: string;
  expectedTeamId: string;
}

/** The account and team a cloud write must still be for, or null when either is unknown. */
export function cloudWriteContext(userId: string | null | undefined, teamId: string | null | undefined): CloudWriteContext | null {
  return userId && teamId ? { expectedUserId: userId, expectedTeamId: teamId } : null;
}

/** What the audit log is told of a request. An older website passes it over. */
interface Audited { audit?: AuditFlags }

type CreateCloudWorkflowOptions = Partial<CloudWriteContext> & Audited & {
  clientRequestId?: string;
  workflow?: Workflow;
};

export async function createCloudWorkflow(name: string, options?: CreateCloudWorkflowOptions): Promise<Workflow> {
  return rowToWorkflow(await createCloudWorkflowRow(name, options));
}

/** The created row itself, revision included. A replayed `clientRequestId` returns the row as it is now. */
export function createCloudWorkflowRow(name: string, options?: CreateCloudWorkflowOptions): Promise<WorkflowRow> {
  const body: WorkflowCreate & Audited = options ? {
    name,
    clientRequestId: options.clientRequestId,
    expectedUserId: options.expectedUserId,
    expectedTeamId: options.expectedTeamId,
    audit: options.audit,
    ...(options.workflow ? {
      ...(options.workflow.description?.trim() ? { description: options.workflow.description } : {}),
      definition: workflowDefinition(options.workflow),
    } : {}),
  } : { name };
  return call<WorkflowRow>('/workflows', { method: 'POST', body: JSON.stringify(body) });
}

/** The document the website stores for a tab: everything but the fields it keeps in columns and the tab's own markers. */
export function workflowDefinition(wf: Workflow): WorkflowDocument {
  const {
    id: _id, name: _name, description: _description,
    cloudPending: _cloudPending, cloudRequestId: _cloudRequestId,
    // Frames are nodes. A list an older editor kept beside them would be read as more frames.
    groups: _groups,
    ...native
  } = wf as Workflow & { groups?: unknown };
  return {
    ...native,
    nodes: wf.nodes ?? [], edges: wf.edges ?? [],
    outputs: wf.outputs ?? {}, environment: wf.environment,
    dependencies: wf.dependencies, parameters: wf.parameters ?? [],
    comments: wf.comments ?? [], version: wf.version, app: wf.app,
  };
}

/**
 * Persist the editor workflow's name/description/definition to its row. With
 * `expectedUpdatedAt` the website refuses (409) to overwrite a row that changed
 * since that revision.
 */
export function saveCloudWorkflow(
  wf: Workflow, context?: CloudWriteContext & Pick<WorkflowWrite, 'expectedUpdatedAt' | 'takenByOthers'> & Audited,
): Promise<WorkflowSaved> {
  const { id, name, description } = wf;
  const body: WorkflowWrite & Audited = {
    name: name || 'Untitled',
    description: description || null,
    definition: workflowDefinition(wf),
    ...context,
  };
  return call<WorkflowSaved>(`/workflows/${id}`, { method: 'PUT', body: JSON.stringify(body) });
}

/**
 * Submit a run to the cloud Batch runner for an already-persisted workflow.
 * `compute` carries either a named preset (resourceProfile) or an arbitrary
 * custom CPU/RAM spec; the server validates it against the team's plan. With
 * `expectedWorkflowUpdatedAt` the website refuses (409) to run a workflow that
 * is not at that revision. `sheet`: the run is a row of a sample sheet.
 */
export function submitCloudRun(
  workflowId: string,
  compute?: RunCompute,
  inputs?: RunInputs,
  parameters?: Record<string, unknown>,
  expectedWorkflowUpdatedAt?: string,
  sheet?: boolean,
): Promise<RunSubmitted> {
  return submitRunRequest(workflowId, {
    workflowId,
    ...(expectedWorkflowUpdatedAt ? { expectedWorkflowUpdatedAt } : {}),
    ...(compute ?? {}),
    ...(inputs ? { inputs } : {}),
    ...(parameters ? { parameters } : {}),
    ...(sheet ? { audit: { sheet: true } } : {}),
  });
}

/** Cancel a website-managed cloud run. Local queue runs use the host API. */
export function cancelCloudRun(runId: string): Promise<RunCancelled> {
  return call<RunCancelled>(`/runs/${encodeURIComponent(runId)}/cancel`, { method: 'POST' });
}

export const CLOUD_RUN_SNAPSHOT_TIMEOUT_MS = 20_000;

/** A monitoring failure does not establish the outcome of the actual run. */
export class CloudRunPollingError extends Error {
  constructor(
    readonly kind: 'timeout' | 'http' | 'invalid-response' | 'network' | 'aborted',
    readonly status?: number,
    /** How long a 429, or a 503, asks the caller to wait, when it says. */
    readonly retryAfterMs?: number,
  ) {
    super(kind === 'http' ? `Cloud status check failed (${status}).` : `Cloud status check ${kind}.`);
    this.name = 'CloudRunPollingError';
  }
}

/** The wait a Retry-After header asks for, in seconds or as a date; undefined when it says nothing usable. */
export function retryAfterMs(header: string | null, now: number = Date.now()): number | undefined {
  if (!header) return undefined;
  const value = header.trim();
  if (/^\d+$/.test(value)) return Number(value) * 1000;
  const at = Date.parse(value);
  return Number.isFinite(at) ? Math.max(0, at - now) : undefined;
}

const RUN_STATUSES: ReadonlySet<string> = new Set(['queued', 'running', 'completed', 'failed', 'cancelled', 'interrupted']);

/**
 * One read of active-run monitoring, bounded including body parsing and
 * non-abortable hosts. `read` turns the answer's JSON into the result, or null
 * when it is not an answer to this question.
 */
async function pollingRequest<T>(path: string, signal: AbortSignal, read: (value: unknown) => T | null): Promise<T> {
  if (signal.aborted) throw new CloudRunPollingError('aborted');
  const controller = new AbortController();
  let deadline: ReturnType<typeof setTimeout> | undefined;
  let rejectAborted: (error: CloudRunPollingError) => void = () => undefined;
  const aborted = new Promise<never>((_, reject) => { rejectAborted = reject; });
  const onAbort = () => {
    rejectAborted(new CloudRunPollingError('aborted'));
    controller.abort();
  };
  signal.addEventListener('abort', onAbort, { once: true });
  const request = (async () => {
    const response = await websiteRequest(path, { signal: controller.signal });
    if (!response.ok) {
      throw new CloudRunPollingError('http', response.status,
        response.status === 429 || response.status === 503 ? retryAfterMs(response.headers.get('Retry-After')) : undefined);
    }
    let value: unknown;
    try { value = await response.json(); } catch { throw new CloudRunPollingError('invalid-response'); }
    const result = read(value);
    if (result === null) throw new CloudRunPollingError('invalid-response');
    return result;
  })();
  try {
    // Promise.race observes late rejection/settlement without adopting old data.
    return await Promise.race([request, aborted, new Promise<never>((_, reject) => {
      deadline = setTimeout(() => {
        reject(new CloudRunPollingError('timeout'));
        controller.abort();
      }, CLOUD_RUN_SNAPSHOT_TIMEOUT_MS);
    })]);
  } catch (error) {
    if (error instanceof CloudRunPollingError) throw error;
    throw new CloudRunPollingError('network');
  } finally {
    clearTimeout(deadline);
    signal.removeEventListener('abort', onAbort);
  }
}

/** `startup` is outside the shared contract; features/runs/runStartup.tsx reads it. */
export type CloudRunSnapshot = RunSnapshot & { startup?: unknown };

/**
 * The state of a run. With a number for `logs` the website answers only the
 * log text after that offset (or the whole log with `logsReset`); an older
 * website ignores it and leaves `logsLength` out: its answer is the whole log
 * every time. With 'none' it answers no log text.
 */
export function getCloudRunForPolling(runId: string, signal: AbortSignal, logs?: number | 'none'): Promise<CloudRunSnapshot> {
  const query = logs === undefined ? '' : logs === 'none' ? '?logs=none' : `?logsFrom=${logs}`;
  return pollingRequest(`/runs/${encodeURIComponent(runId)}${query}`, signal, value => {
    const snapshot = value as RunSnapshot | null;
    if (!snapshot || typeof snapshot !== 'object' || snapshot.id !== runId
      || (typeof snapshot.logs !== 'string' && logs !== 'none') || !RUN_STATUSES.has(snapshot.status)
      || (snapshot.logsLength !== undefined && !(Number.isSafeInteger(snapshot.logsLength) && snapshot.logsLength >= 0))) return null;
    return { ...snapshot, logsReset: snapshot.logsReset === true || null, workflowContext: parseCloudRunContext(snapshot.workflowContext) };
  });
}

function isRunEvent(value: unknown): value is RunEvent {
  const event = value as Partial<RunEvent> | null;
  return typeof event === 'object' && event !== null && Number.isSafeInteger(event.seq)
    && typeof event.type === 'string' && typeof event.createdAt === 'string';
}

/** One page of a run's event log: at most `limit` events after `afterSeq`, in seq order. */
export function getRunEventPage(runId: string, afterSeq: number, limit: number, signal: AbortSignal): Promise<RunEventPage> {
  return pollingRequest(`/runs/${encodeURIComponent(runId)}/events?after_seq=${afterSeq}&limit=${limit}`, signal, value => {
    const page = (value as ApiEnvelope<RunEventPage> | null)?.data;
    return Array.isArray(page?.events) && page.events.every(isRunEvent) ? page : null;
  });
}

/** Bounded, team-scoped metadata for restoring the editor's cloud run drawer. */
export async function listCloudRunSummaries(): Promise<RunSummary[]> {
  const summaries = await call<RunSummary[]>('/runs?view=summary');
  if (!Array.isArray(summaries)) throw new Error('Could not restore cloud run history');
  return summaries.filter(run => typeof run?.id === 'string' && typeof run.status === 'string').slice(0, 50);
}

/** Current signed-in user identity (cloud editor / local app). */
export function getCurrentUser(signal?: AbortSignal): Promise<Me> {
  return call<Me>('/me', signal ? { signal } : {});
}

/**
 * Mint a per-room collaboration token for the cloud editor's Yjs WebSocket.
 * Throws if the user's team doesn't own the workflow (the website enforces it).
 */
export function getCollabClientToken(workflowId: string): Promise<CollabToken> {
  return call<CollabToken>('/collab/token', {
    method: 'POST',
    body: JSON.stringify({ workflowId, protocol: ROOM_PROTOCOL }),
  });
}

/** Invite a collaborator to the team by email (Clerk sends the email). */
export function inviteCollaborator(
  email: string,
  role: 'admin' | 'member' = 'member',
): Promise<{ email: string; role: string }> {
  return call<{ email: string; role: string }>('/team/invite', {
    method: 'POST',
    body: JSON.stringify({ email, role }),
  });
}

/**
 * Fetch the team's credit balance for the cloud editor badge. Returns null on
 * any error (signed-out, no org, network) so the badge degrades gracefully.
 * The route answers its object bare, not in the envelope.
 */
export async function getCloudCredits(): Promise<Credits | null> {
  try {
    const res = await websiteRequest('/billing/credits');
    if (!res.ok) return null;
    const j = await res.json() as Partial<Credits> | null;
    if (typeof j?.remaining !== 'number') return null;
    return {
      remaining: j.remaining,
      monthlyCredits: j.monthlyCredits ?? 0,
      usedCredits: j.usedCredits ?? 0,
      plan: j.plan ?? '',
      assistant: j.assistant,
    };
  } catch {
    return null;
  }
}

/** Ask the cloud for a presigned S3 PUT url to upload a file under the team. */
export function presignCloudUpload(filename: string, contentType: string, size: number): Promise<PresignResponse> {
  return call<PresignResponse>('/files/presign', {
    method: 'POST',
    body: JSON.stringify({ filename, contentType, size }),
  });
}

// The revision of the row each mapped workflow came from. A workflow is plain
// content that is saved and exported as it is, so its revision travels beside
// it instead of in it.
const rowRevisions = new WeakMap<Workflow, string>();
const rowsRead = new WeakMap<Workflow, WorkflowRow['definition']>();

/** The revision of the cloud row this workflow was read from, for the next save of it to name. */
export function cloudWorkflowRevision(wf: Workflow): string | undefined {
  return rowRevisions.get(wf);
}

/** What the cloud row this workflow was read from holds, as it is stored. */
export function cloudWorkflowStored(wf: Workflow): WorkflowRow['definition'] | undefined {
  return rowsRead.get(wf);
}

/** A row as the website answers it; a row rebuilt from a save key has no revision. */
export function rowToWorkflow(row: Omit<WorkflowRow, 'updatedAt'> & { updatedAt?: string }): Workflow {
  const def: Partial<WorkflowDocument> = row.definition || {};
  const {
    id: _id, name: _name, description: _description,
    cloudPending: _cloudPending, cloudRequestId: _cloudRequestId,
    ...native
  } = def;
  // A row an older editor saved may list its frames as groups: read, they are frame nodes.
  const workflow = framesFromLegacyGroups<Workflow>({
    ...native,
    id: row.id,
    version: (def.version as string) || '2.0',
    app: (def.app as string) || 'bionodulo',
    name: row.name,
    description: row.description || '',
    nodes: (def.nodes as Workflow['nodes']) ?? [],
    edges: (def.edges as Workflow['edges']) ?? [],
    outputs: (def.outputs as Workflow['outputs']) ?? {},
    environment: def.environment as Workflow['environment'],
    dependencies: def.dependencies as Workflow['dependencies'],
    parameters: (def.parameters as Workflow['parameters']) ?? [],
    comments: (def.comments as Workflow['comments']) ?? [],
  });
  if (row.updatedAt) {
    rowRevisions.set(workflow, row.updatedAt);
    rowsRead.set(workflow, row.definition);
  }
  return workflow;
}
