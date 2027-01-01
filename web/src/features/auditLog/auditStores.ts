// Where the audit log of a workflow is read, behind one function: the website,
// for a workflow saved in the cloud (also inside a chat); this computer (the
// app's own backend), for a workflow of the desktop app; the host of a shared
// session, for a workflow this person joined there.

import { apiGet } from '../../api/client';
import { collabHostOf } from '../../api/remoteBase';
import { call } from '../../api/website';
import { ownSession } from '../../auth/authStorage';
import { personName, whereKept } from '../workflow/whereKept';
import type { WorkflowAudit, WorkflowAuditEntry } from './auditEntries';
import type { WorkflowChanges } from './workflowChanges';

/** Reads the newest entries, or those before a moment; only what an AI did when `assistant`. */
export type ReadAudit = (query: { before?: string; assistant: boolean }) => Promise<WorkflowAudit>;

export type AuditOf = { read: ReadAudit } | { read: null; why: 'unsaved' | 'guest' | 'ended' };

const PAGE = 50;

function queryOf({ before, assistant }: Parameters<ReadAudit>[0], more: Record<string, string> = {}): string {
  return new URLSearchParams({ ...more, limit: String(PAGE), ...(before ? { before } : {}), ...(assistant ? { assistant: '1' } : {}) }).toString();
}

/** An entry as the routes of a session answer it. */
interface RoomEntry {
  id: string; user_id: string; user_name: string; action: string; performed_at: string; target_type: string; target_id: string;
  payload: { changes?: WorkflowChanges; assistant?: boolean; app?: string; notes?: WorkflowAuditEntry['notes'] };
}

/** The host's route knows no page and no AI: the moment of the last entry comes once more, and what an AI did is picked out here. */
async function atHost(id: string, { before, assistant }: Parameters<ReadAudit>[0]): Promise<WorkflowAudit> {
  const host = collabHostOf(id);
  const params = new URLSearchParams({ limit: String(PAGE + 1), ...(before ? { to_date: before } : {}) }).toString();
  const { entries: rows } = await apiGet<{ entries: RoomEntry[] }>(
    `api/collab/workflows/${encodeURIComponent(id)}/audit?${params}`, { collabHost: host });
  const me = host ? host.guest?.user.id : ownSession()?.user.id;
  const entries = rows.filter(row => row.performed_at !== before).map(row => ({
    id: row.id, at: row.performed_at, action: row.action as WorkflowAuditEntry['action'],
    person: row.user_name || null, mine: row.user_id === me,
    app: row.payload.app ?? null, assistant: row.payload.assistant === true, changes: row.payload.changes ?? null,
    runId: row.target_type === 'run' ? row.target_id : null, notes: row.payload.notes ?? [],
    // TRIGGER in bionodulo/collab/audit.py.
    ...(row.user_id === 'trigger' && { trigger: true as const }),
  }));
  return {
    entries: assistant ? entries.filter(entry => entry.assistant) : entries,
    next: rows.length > PAGE ? rows[rows.length - 1].performed_at : null,
  };
}

/** The app does not know who started a run here: it was the person at this computer. */
async function here(id: string, query: Parameters<ReadAudit>[0]): Promise<WorkflowAudit> {
  const { entries, next } = await apiGet<WorkflowAudit>(`api/workflow_audit?${queryOf(query, { workflow_id: id })}`);
  return { entries: entries.map(entry => (entry.mine && !entry.person ? { ...entry, person: personName() || null } : entry)), next };
}

/** Where the audit log of the open workflow is, as things stand now. */
export function auditOf(id: string): AuditOf {
  const kept = whereKept(id);
  switch (kept) {
    case 'cloud': return { read: query => call<WorkflowAudit>(`/workflows/${encodeURIComponent(id)}/audit?${queryOf(query)}`) };
    case 'here': return { read: query => here(id, query) };
    case 'host': return { read: query => atHost(id, query) };
    default: return { read: null, why: kept };
  }
}
