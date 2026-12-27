// Where the versions of a workflow are kept, behind one interface:
// - the website, for a workflow saved in the cloud;
// - this computer (the app's own backend), for a workflow of the desktop app;
// - the host of a shared session, for a workflow this person joined there.
//
// A restore keeps the workflow as it is first, wherever that is, and then is
// one undo step in the open tab. The open room gets it like any other change
// of the whole workflow. Loaded with the Versions dialog.

import type { Workflow as WorkflowDocument, WorkflowRow, WorkflowVersion, WorkflowVersionContent } from '@bionodulo/contract';
import { getDefaultStore } from 'jotai';
import { apiDelete, apiGet, apiPost, apiRequest, ApiError } from '../../api/client';
import { collabHostOf } from '../../api/remoteBase';
import { call, rowToWorkflow, WebsiteApiError } from '../../api/website';
import { ownSession } from '../../auth/authStorage';
import { isTunnelGuest } from '../../auth/identity';
import { cloudInviteSessionAtom } from '../../auth/inviteSession';
import { getCommandContext, type CommandServices } from '../../commands/context';
import { authUserAtom, cloudConfigAtom } from '../../state/appAtoms';
import { collabRoom, collabRoomIdAtom, collabSessionAtom } from '../../state/collabSession';
import { noteForeignContent } from '../runs/foreignContent';
import type { CloudRows } from '../workflow/cloudSaveQueue';
import { workflowDocuments } from '../workflow/documents';
import { frameIfRebuilt } from '../workflow/frameReplaced';
import { noteDroppedLinks, normalizeWorkflow, workflowSaveKey, type OpenWorkflow } from '../workflow/openWorkflow';
import { withVersion } from './versionContent';

export interface VersionStore {
  /** Newest first. */
  list(): Promise<WorkflowVersion[]>;
  /** The workflow document a version holds. */
  read(versionId: string): Promise<Record<string, unknown>>;
  /** Keeps the workflow as it is on screen under a name. */
  save(name: string): Promise<void>;
  rename(versionId: string, name: string): Promise<void>;
  remove(versionId: string): Promise<void>;
  /** Puts a version in the place of the open workflow, which is kept as a version first. False when it holds just that already. */
  restore(versionId: string): Promise<boolean>;
}

/** Why something was not done: the workflow is not what it was, the version is gone, or there is no place for one more name. */
export class VersionRefusedError extends Error {
  constructor(readonly reason: 'moved' | 'gone' | 'names') {
    super(`Refused: ${reason}`);
    this.name = 'VersionRefusedError';
  }
}

/** The versions of a workflow, or why there are none to show. */
export type VersionsOf =
  | { store: VersionStore; readOnly: boolean }
  | { store: null; why: 'unsaved' | 'guest' | 'ended' };

function services(): CommandServices {
  const context = getCommandContext();
  if (!context) throw new Error('The editor is not there');
  return context.services;
}

/** The open tab as last drawn. The dialog closes with it, so another workflow is a change of tab under way. */
function openTab(id: string): OpenWorkflow {
  const workflow = services().getActiveWorkflow();
  if (workflow.id !== id) throw new VersionRefusedError('moved');
  return workflow as OpenWorkflow;
}

/** A refusal of either server in the words this module has for it; anything else as it is. */
async function asked<T>(request: Promise<T>): Promise<T> {
  try {
    return await request;
  } catch (error) {
    const status = error instanceof ApiError || error instanceof WebsiteApiError ? error.status : 0;
    if (status === 404) throw new VersionRefusedError('gone');
    if (status === 422) throw new VersionRefusedError('names');
    throw error;
  }
}

/** Puts what a version holds into the open tab, as one undo step, and into its room. */
function putIntoTab(id: string, held: Record<string, unknown>): void {
  const before = openTab(id);
  const { workflow: next, dropped } = withVersion(before, held);
  workflowDocuments.contentReplaced(id);
  // Anyone in a session may have made it: a queue mode waits for a press of Run.
  noteForeignContent(before, next);
  if (getDefaultStore().get(collabRoomIdAtom) === id) collabRoom.current?.replaceWorkflow(next);
  services().replaceOpenWorkflow(next);
  frameIfRebuilt(before, next);
  noteDroppedLinks(id, next.name, dropped);
}

/** Whether a restore would change the open tab at all. */
function changesTab(id: string, held: Record<string, unknown>): boolean {
  const tab = openTab(id);
  return workflowSaveKey(withVersion(tab, held).workflow) !== workflowSaveKey(tab);
}

// --- The website -----------------------------------------------------------

function cloudVersions(id: string, { queue, adopt }: CloudRows): VersionStore {
  const path = `/workflows/${encodeURIComponent(id)}/versions`;
  const write = <T>(method: string, to: string, body: object) => (
    asked(call<T>(to, { method, body: JSON.stringify({ ...queue.writeContext, ...body }) })));

  /**
   * Sends a request about the workflow as it is on screen: the row holds it
   * first, and the request names the revision at which it does, so the website
   * refuses it when somebody else saved meanwhile. In a live session that is
   * a colleague's save of the same content most of the time, which the save
   * queue tells from a change made elsewhere (revisionForRun). The tab's own
   * saves wait, so that none names the revision this request replaces.
   */
  const atItsRevision = async <T>(send: (expectedUpdatedAt: string | undefined) => Promise<T>): Promise<T> => {
    const release = queue.hold(id);
    try {
      const tab = openTab(id);
      await queue.saveNow(tab).catch((error: unknown) => {
        throw workflowDocuments.isConflicted(id) ? new VersionRefusedError('moved') : error;
      });
      let revision = queue.revision(id);
      for (let tries = 0; ; tries += 1) {
        try {
          return await send(revision);
        } catch (error) {
          if (!(error instanceof WebsiteApiError) || error.status !== 409) throw error;
          const next = tries < 2 ? await queue.revisionForRun(tab).catch(() => null) : null;
          if (!next || next === revision) throw new VersionRefusedError('moved');
          revision = next;
        }
      }
    } finally {
      release();
    }
  };

  return {
    list: () => call<WorkflowVersion[]>(path),
    read: async versionId => (await asked(call<WorkflowVersionContent>(`${path}/${versionId}`))).definition,
    save: name => atItsRevision(async expectedUpdatedAt => { await write('POST', path, { name, expectedUpdatedAt }); }),
    rename: async (versionId, name) => { await write('PUT', `${path}/${versionId}`, { name }); },
    remove: async versionId => { await asked(call(`${path}/${versionId}`, { method: 'DELETE' })); },
    restore: versionId => atItsRevision(async expectedUpdatedAt => {
      const row = await write<WorkflowRow>('POST', `${path}/${versionId}/restore`, { expectedUpdatedAt });
      if (row.updatedAt === expectedUpdatedAt || !queue.alive()) return false;
      const before = openTab(id);
      const restored = rowToWorkflow(row);
      adopt(restored, row.updatedAt);
      frameIfRebuilt(before, normalizeWorkflow(restored));
      return true;
    }),
  };
}

// --- This computer ---------------------------------------------------------

const OWN = 'api/workflow_versions';

/** Whose work it is, as far as the app knows: the name given in a session, or that of the account. */
function personName(): string {
  const store = getDefaultStore();
  const inSession = store.get(collabSessionAtom).status === 'active' ? ownSession()?.user.name : undefined;
  return inSession ?? store.get(authUserAtom)?.name ?? '';
}

/** Hands a state of a workflow to the app's own backend; how long until a replaced one is due again. */
export function keepOnThisComputer(
  workflow: WorkflowDocument,
  state: { kind: 'replaced' | 'before_restore' | 'named'; name?: string; saved_at?: string; taken_by_others?: boolean },
): Promise<{ next_in: number }> {
  return apiPost(OWN, { workflow_id: workflow.id, definition: workflow, saved_by: personName(), ...state });
}

function ownVersions(id: string): VersionStore {
  const one = (versionId: string) => `${OWN}/${encodeURIComponent(versionId)}`;
  const document = () => openTab(id) as unknown as WorkflowDocument;
  const read = async (versionId: string) => (await asked(apiGet<WorkflowVersionContent>(one(versionId)))).definition;
  return {
    list: async () => (await apiGet<{ versions: WorkflowVersion[] }>(`${OWN}?workflow_id=${encodeURIComponent(id)}`)).versions,
    read,
    save: async name => { await asked(keepOnThisComputer(document(), { kind: 'named', name })); },
    rename: async (versionId, name) => { await asked(apiRequest(one(versionId), { method: 'PUT', json: { name } })); },
    remove: async versionId => { await asked(apiDelete(one(versionId))); },
    restore: async versionId => {
      const held = await read(versionId);
      if (!changesTab(id, held)) return false;
      const savedAt = workflowDocuments.savedAt(id);
      await keepOnThisComputer(document(), {
        kind: 'before_restore', ...(savedAt ? { saved_at: new Date(savedAt).toISOString() } : {}),
      });
      putIntoTab(id, held);
      return true;
    },
  };
}

// --- The host of a session -------------------------------------------------

interface SessionVersion {
  id: string; name: string | null; auto_save: boolean; user_name: string; node_count: number; edge_count: number; created_at: string;
}

function sessionVersions(id: string): VersionStore {
  // The host of the room, or the backend this guest was served from.
  const host = { collabHost: collabHostOf(id) };
  const ofWorkflow = `api/collab/workflows/${encodeURIComponent(id)}/versions`;
  const one = (versionId: string) => `api/collab/versions/${encodeURIComponent(versionId)}`;
  return {
    list: async () => (await apiGet<{ versions: SessionVersion[] }>(ofWorkflow, host)).versions.map(version => ({
      id: version.id, name: version.name, automatic: version.auto_save, savedAt: version.created_at,
      savedBy: version.user_name || null, nodeCount: version.node_count, edgeCount: version.edge_count,
    })),
    read: async versionId => (await asked(apiGet<{ definition: Record<string, unknown> }>(one(versionId), host))).definition,
    save: async name => { await asked(apiPost(ofWorkflow, { name }, host)); },
    rename: async (versionId, name) => { await asked(apiRequest(one(versionId), { ...host, method: 'PUT', json: { name } })); },
    remove: async versionId => { await asked(apiDelete(one(versionId), host)); },
    restore: async versionId => {
      await apiPost(ofWorkflow, { before_restore: true }, host);
      const { snapshot } = await asked(apiPost<{ snapshot: Record<string, unknown> }>(`${one(versionId)}/restore`, undefined, host));
      putIntoTab(id, snapshot);
      return true;
    },
  };
}

/** Where the versions of the open workflow are, as things stand now. */
export function versionsOf(id: string): VersionsOf {
  const store = getDefaultStore();
  if (store.get(cloudConfigAtom)?.editorMode) {
    const rows = services().cloudRows();
    if (rows?.queue.isServerBacked(id)) return { store: cloudVersions(id, rows), readOnly: false };
    const invite = store.get(cloudInviteSessionAtom);
    return { store: null, why: invite && !invite.member && invite.workflowId === id ? 'guest' : 'unsaved' };
  }
  if (!collabHostOf(id) && !isTunnelGuest()) return { store: ownVersions(id), readOnly: false };
  // A page that came through the host's tunnel is still there after the session.
  if (!collabHostOf(id) && store.get(collabSessionAtom).status !== 'active') return { store: null, why: 'ended' };
  const inRoom = store.get(collabRoomIdAtom) === id;
  return { store: sessionVersions(id), readOnly: inRoom && collabRoom.current?.canWrite() === false };
}
