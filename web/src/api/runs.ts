// Submitting a run: to the engine on this machine, or to the cloud runner.

import i18n from '../i18n';
import { isCuratedTemplateInputArtifact } from '../localTemplates';
import { logError } from '../state/logging';
import type { RunRecord, Workflow } from '../types';
import { apiRequest } from './client';
import { getMcpRuntime } from '../mcp/runtime';
import type { RunCompute, RunInputs } from '@bionodulo/contract';
import { CloudRunSubmissionError, FormerAccountRunError, submitCloudRun as requestCloudRun } from './website';

export interface RunOptions {
  no_cache?: boolean;
  name?: string;
  environment?: string;
  force_nodes?: string[];
  target_nodes?: string[];
  parameters?: Record<string, unknown>;
  dry_run?: boolean;
  resume_checkpoint?: Record<string, unknown>;
  /** Cloud compute selection (preset or custom CPU/RAM) for the Batch run. */
  compute?: RunCompute;
  /** Local "Run on Cloud": take the cloud submit path even when not in editor
   *  mode (persist to the team DB + submit to Batch instead of the local host). */
  forceCloud?: boolean;
  /** Cloud run inputs (e.g. uploaded-file key map from the pre-flight). */
  inputs?: RunInputs;
  /** The run is a row of a sample sheet. In the cloud it is saved into the open tab's own workflow. The audit log is told. */
  sheetRow?: boolean;
}

/** The cloud workflow a run is submitted for. */
export interface CloudRunTarget {
  id: string;
  /** The revision the row holds the definition at, when the editor tracks it: the run is refused if the row has moved on. */
  revision?: string;
}

/** What a cloud submission needs from the editor it was started in. */
export interface CloudRunHost {
  /** Throws once the account or team the run was started for is no longer the open one. */
  ensureOwner(): void;
  /** Stores the definition, unless its row already holds it, and resolves to the cloud workflow to run. */
  persist(wf: Workflow): Promise<CloudRunTarget>;
  /** The key of what to say when the stored workflow was deleted; by default that the tab lost its cloud copy. */
  deletedMessageKey?: string;
  /**
   * The run was refused because the row is no longer at the revision named.
   * Resolves to a revision at which the row holds this definition (the row's
   * own if it only moved, or that of a write of this definition where the
   * editor may replace what the row holds), to null if the editor itself has
   * saved another one since, and throws if the row holds someone else's.
   */
  currentRevision?(wf: Workflow, id: string): Promise<string | null>;
}

/** Queue a run on the engine of this machine. */
export async function submitLocalRun(wf: Workflow, options?: RunOptions): Promise<RunRecord> {
  const response = await apiRequest('/runs', {
    method: 'POST',
    json: {
      workflow: wf,
      workflow_id: wf.id || null,
      name: options?.name || wf.name || i18n.t('common.untitled'),
      no_cache: options?.no_cache || false,
      environment: options?.environment || null,
      force_nodes: options?.force_nodes || [],
      target_nodes: options?.target_nodes || [],
      parameters: options?.parameters || {},
      ...(options?.dry_run !== undefined ? { dry_run: options.dry_run } : {}),
      ...(options?.resume_checkpoint !== undefined ? { resume_checkpoint: options.resume_checkpoint } : {}),
      ...(options?.sheetRow ? { audit: { sheet: true } } : {}),
    },
  });
  return await response.json() as RunRecord;
}

/**
 * Store the current definition, then submit it to the cloud runner: the hosted
 * editor's Run, and the desktop's Run on Cloud. Nothing is stored or submitted
 * for a request the cloud runner cannot honour.
 */
export async function submitCloudRun(wf: Workflow, options: RunOptions | undefined, host: CloudRunHost): Promise<RunRecord> {
  // Only a cloud run needs it, so it does not load with the editor.
  const { collectLocalInputArtifacts } = await import('../utils/workflowFiles');
  host.ensureOwner();
  if (options?.dry_run) {
    throw new Error('Dry-run execution previews are available in the desktop app. Use cloud validation before submitting a cloud run.');
  }
  const unsupportedOptions = [
    options?.target_nodes?.length ? 'target_nodes' : null,
    options?.force_nodes?.length ? 'force_nodes' : null,
    options?.resume_checkpoint !== undefined ? 'resume_checkpoint' : null,
    options?.environment ? 'environment' : null,
    options?.no_cache === true ? 'no_cache' : null,
  ].filter((option): option is string => option !== null);
  if (unsupportedOptions.length > 0) {
    throw new Error(
      `Cloud runs do not yet support these execution options: ${unsupportedOptions.join(', ')}`,
    );
  }
  const stagedPaths = new Set(Object.keys(options?.inputs?.artifacts ?? {}));
  // A file named only inside a subgraph is left to the website, which knows
  // whether the run would read it and names the step when it refuses the run.
  const unstagedPaths = collectLocalInputArtifacts(wf, options?.parameters ?? {}, {}, { includeCloudUploads: true })
    .filter(artifact => !artifact.nested && !isCuratedTemplateInputArtifact({ ...artifact, path: artifact.path.trim() }))
    .map(artifact => artifact.path)
    .filter(path => !stagedPaths.has(path));
  if (unstagedPaths.length > 0) {
    throw new Error(
      `Cloud run has unstaged local input paths: ${unstagedPaths.join(', ')}`,
    );
  }
  let target: CloudRunTarget;
  try {
    target = await host.persist(wf);
  } catch (err) {
    logError('cloud.run.save', err);
    throw err;
  }
  host.ensureOwner();
  // The website answers "not found" for a row someone deleted: the person is
  // told that, not the bare refusal.
  const request = (revision?: string) => requestCloudRun(
    target.id, options?.compute, options?.inputs, options?.parameters, revision, options?.sheetRow).catch((err: unknown) => {
    if (err instanceof CloudRunSubmissionError && err.status === 404 && !err.outcomeUnknown) {
      throw new CloudRunSubmissionError(i18n.t(host.deletedMessageKey ?? 'cloudSave.runDeletedMessage'), false, err.workflowId, 404);
    }
    throw err;
  });
  let res: Awaited<ReturnType<typeof request>>;
  try {
    res = await request(target.revision);
  } catch (err) {
    // The run is submitted once more, against a revision at which the row
    // holds the definition that was asked to run, and never against another.
    if (!(target.revision && host.currentRevision && err instanceof CloudRunSubmissionError && err.status === 409)) throw err;
    host.ensureOwner();
    const revision = await host.currentRevision(wf, target.id);
    host.ensureOwner();
    // At the revision that was named the row has not moved: the refusal was
    // about something else, as when the run was cancelled while the website
    // was still preparing it, and a second submission would start it again.
    if (revision === null || revision === target.revision || Date.parse(revision) === Date.parse(target.revision)) throw err;
    // Inside an MCP host the person reviewed this attempt already.
    getMcpRuntime()?.allowResubmission(target.id);
    res = await request(revision);
  }
  try {
    host.ensureOwner();
  } catch {
    // It runs, in the account it was started in: not a failure, and no run of the account that is open now.
    throw new FormerAccountRunError('The run was started in the account used before.');
  }
  // Outside the shared contract: there when the run got a larger machine than it asked for.
  const { notice, machine } = res as { notice?: string; machine?: unknown };
  if (notice) void import('../features/cloudRuns/machines').then(machines => machines.sayLargerMachine(machine), () => undefined);
  return {
    run_id: res.runId,
    status: 'submitted',
    cloud: true,
    cloud_workflow_id: target.id,
    name: options?.name,
    workflow_name: wf.name,
  } as unknown as RunRecord;
}
