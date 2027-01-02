// Desktop "Run on Cloud": which cloud workflow a local workflow runs as. A
// local workflow id is generated in this browser and names no cloud row, so
// the desktop remembers the row it created, per account and team. Loaded with
// the first such run.

import type { WorkflowSaved } from '@bionodulo/contract';
import {
  createCloudWorkflowRow,
  getCurrentUser,
  saveCloudWorkflow,
  WebsiteApiError,
  type CloudWriteContext,
} from '../../api/website';
import i18n from '../../i18n';
import { logError } from '../../state/logging';
import type { Workflow } from '../../types';
import type { AuditFlags } from '../auditLog/saveMarks';
import { createRequestId } from '../workflow/openWorkflow';

export const RUN_TARGETS_KEY = 'bionodulo.cloud.runTargets';
const MAX_RUN_TARGETS = 200;

/**
 * The cloud row behind a local workflow, for one account and team: the row and
 * the revision this desktop last wrote, or the creation key of a POST whose
 * response was never seen (replaying it resolves the same row).
 */
type RunTargetRow = { cloudId: string; updatedAt: string } | { requestId: string };
type RunTarget = { userId: string; teamId: string } & RunTargetRow;

function runTargetKey(owner: CloudWriteContext, localId: string): string {
  return [owner.expectedTeamId, owner.expectedUserId, localId].map(encodeURIComponent).join('/');
}

function readRunTargets(storageKey: string | null): Record<string, RunTarget> {
  if (!storageKey) return {};
  const text = (value: unknown): value is string => typeof value === 'string' && value !== '';
  try {
    const parsed = JSON.parse(localStorage.getItem(storageKey) || '{}') as unknown;
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return {};
    const targets: Record<string, RunTarget> = {};
    // Entries without an owner or a revision were written before rows were
    // checked; they cannot prove a row unchanged, so they are dropped.
    for (const [key, value] of Object.entries(parsed as Record<string, unknown>)) {
      const target = (value ?? {}) as Partial<Record<'userId' | 'teamId' | 'cloudId' | 'updatedAt' | 'requestId', unknown>>;
      if (!text(target.userId) || !text(target.teamId)) continue;
      const owner = { userId: target.userId, teamId: target.teamId };
      if (text(target.cloudId) && text(target.updatedAt)) {
        targets[key] = { ...owner, cloudId: target.cloudId, updatedAt: target.updatedAt };
      } else if (text(target.requestId)) {
        targets[key] = { ...owner, requestId: target.requestId };
      }
    }
    return targets;
  } catch { return {}; }
}

function writeRunTarget(storageKey: string | null, key: string, target: RunTarget | null): void {
  if (!storageKey) return;
  const targets = readRunTargets(storageKey);
  delete targets[key];
  if (target) targets[key] = target;
  // Insertion order is recency order; keep the newest entries.
  const kept = Object.fromEntries(Object.entries(targets).slice(-MAX_RUN_TARGETS));
  try {
    localStorage.setItem(storageKey, JSON.stringify(kept));
  } catch (err) {
    logError('cloud.run.targets', err);
  }
}

/** The signed-in account and team. The desktop's config has none, so it asks the website. */
async function runOnCloudOwner(writeContext: CloudWriteContext | null): Promise<CloudWriteContext> {
  if (writeContext) return writeContext;
  const me = await getCurrentUser();
  if (!me?.id || !me.team?.id) throw new Error('Cloud account unavailable');
  return { expectedUserId: me.id, expectedTeamId: me.team.id };
}

function sameInstant(a: string | null | undefined, b: string | null | undefined): boolean {
  return Boolean(a && b) && Date.parse(a!) === Date.parse(b!);
}

/**
 * Update the cloud workflow this local workflow ran as before, or create it
 * once; resolves to its id. The update names the revision this desktop wrote,
 * so a row that was edited or renamed in the cloud since then is left as it is
 * and a new row is created instead; so is a row that no longer exists. Rows
 * are remembered per account and team, and every write names that account and
 * team, so the website refuses it if the sign-in changed meanwhile. `audit` is
 * what the row's audit log is told of the write.
 */
export async function persistRunOnCloudTarget(
  wf: Workflow, writeContext: CloudWriteContext | null, storageKey: string | null, audit?: AuditFlags,
): Promise<string> {
  const owner = await runOnCloudOwner(writeContext);
  const key = wf.id ? runTargetKey(owner, wf.id) : null;
  const remember = (row: RunTargetRow | null) => {
    if (key) writeRunTarget(storageKey, key, row && { userId: owner.expectedUserId, teamId: owner.expectedTeamId, ...row });
  };
  const rememberRow = (row: Pick<WorkflowSaved, 'id' | 'updatedAt'>) => remember(row.updatedAt ? { cloudId: row.id, updatedAt: row.updatedAt } : null);
  const update = async (cloudId: string, expectedUpdatedAt: string) => {
    rememberRow(await saveCloudWorkflow({ ...wf, id: cloudId }, { ...owner, expectedUpdatedAt, audit }));
    return cloudId;
  };
  const create = async (requestId: string) => {
    remember({ requestId });
    const row = await createCloudWorkflowRow(wf.name || i18n.t('common.untitled'), {
      clientRequestId: requestId, workflow: wf, ...owner, audit,
    });
    if (!row.id) throw new Error('Cloud workflow has no ID');
    return row;
  };

  const target = key ? readRunTargets(storageKey)[key] : undefined;
  if (target && 'cloudId' in target) {
    try {
      return await update(target.cloudId, target.updatedAt);
    } catch (err) {
      // 404: deleted. 409: changed in the cloud since this desktop wrote it.
      if (!(err instanceof WebsiteApiError && (err.status === 404 || err.status === 409))) throw err;
      remember(null);
    }
  }
  if (target && 'requestId' in target) {
    // A replay returns the row as it is now, not this definition. It takes
    // this definition only if nothing changed it since it was created.
    const replayed = await create(target.requestId);
    if (sameInstant(replayed.createdAt, replayed.updatedAt)) return update(replayed.id, replayed.updatedAt);
  }
  const created = await create(createRequestId());
  rememberRow(created);
  return created.id;
}
