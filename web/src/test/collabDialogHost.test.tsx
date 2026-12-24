// With a session at a host on another machine open, the dialogs about a
// workflow ask that host only when it is the workflow joined there. What the
// person does with their other tabs stays with their own backend. The API
// client is the real one: these tests read where each request goes.

import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { setCollabHost } from '../api/remoteBase';
import { setAuthSession } from '../auth/authStorage';
import AuditLog from '../collab/AuditLog';
import ShareDialog from '../collab/ShareDialog';
import UserList from '../collab/UserList';
import type { LivePresenceUser } from '../collab/types';
import VersionHistory from '../collab/VersionHistory';
import { collabSessionAtom, IDLE_COLLAB_SESSION } from '../state/collabSession';
import '../i18n';

vi.mock('../state/logging', () => ({ logError: vi.fn() }));
const asked = vi.hoisted(() => ({ confirmDialog: vi.fn(async () => true), promptDialog: vi.fn(async () => 'before the review') }));
vi.mock('../components/ui', async importOriginal => ({ ...await importOriginal<object>(), ...asked }));

const TUNNEL = 'https://anyone.trycloudflare.com';
const host = { base: TUNNEL, guest: { token: 'GUEST', user: { id: 'guest-1', name: 'Grace', color: '#123456' } } };
const store = getDefaultStore();

interface Sent { method: string; to: 'tunnel' | 'own'; path: string; token: string | undefined; body: string; }
let sent: Sent[] = [];
const requests = () => sent.map(({ method, to, path }) => `${method} ${to} ${path}`);

const version = (id: string) => ({
  id, workflow_id: 'w', user_id: 'guest-1', user_name: 'Grace', name: id, auto_save: false, node_count: 1, edge_count: 0,
  created_at: '2026-12-01T10:00:00Z',
});

beforeEach(() => {
  sent = [];
  localStorage.clear();
  setAuthSession({ token: 'OWN', user: { id: 'u_1', name: 'Ada', color: '#123456', kind: 'guest' } });
  setCollabHost(host, 'room-1');
  store.set(collabSessionAtom, {
    ...IDLE_COLLAB_SESSION, status: 'active', host, joined: { workflowId: 'room-1', role: 'editor' }, invite: { workflowId: 'room-1', inviteToken: 'inv', host },
  });
  vi.stubGlobal('URL', Object.assign(URL, { createObjectURL: () => 'blob:x', revokeObjectURL: () => undefined }));
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => undefined);
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init: RequestInit = {}) => {
    const url = String(input);
    const path = url.replace(TUNNEL, '');
    sent.push({
      method: init.method ?? 'GET', to: url.startsWith(TUNNEL) ? 'tunnel' : 'own', path,
      token: new Headers(init.headers).get('Authorization')?.replace('Bearer ', ''), body: String(init.body ?? ''),
    });
    const body = path.endsWith('/versions') ? { versions: [version('v2'), version('v1')] }
      : path.includes('/diff/') ? { nodes_added: [], nodes_removed: [], nodes_modified: [], edges_added: [], edges_removed: [], summary: '' }
        : path.includes('/shares/') ? { shares: [
          { id: 's-me', workflow_id: path.split('/').at(-1), user_id: 'guest-1', role: 'owner' },
          { id: 's-lin', workflow_id: path.split('/').at(-1), user_id: 'lin', role: 'viewer' },
        ] }
          : { entries: [], snapshot: {} };
    return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } });
  }));
});
afterEach(() => {
  setCollabHost(null);
  store.set(collabSessionAtom, IDLE_COLLAB_SESSION);
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

const arrived = (request: string) => waitFor(() => expect(requests()).toContain(request));
const press = (name: string, at = 0) => fireEvent.click(screen.getAllByRole('button', { name })[at]);

/** Everything the version sheet can ask. */
async function useVersions(workflowId: string, to: Sent['to']) {
  const view = render(<VersionHistory workflowId={workflowId} isOpen onClose={() => undefined} onRestore={() => undefined} />);
  await screen.findByText('v2');
  press('+ Save');
  await arrived(`POST ${to} /api/collab/workflows/${workflowId}/versions`);
  press('Diff');
  await arrived(`GET ${to} /api/collab/versions/v1/diff/v2`);
  press('Delete');
  await arrived(`DELETE ${to} /api/collab/versions/v2`);
  press('Restore');
  await arrived(`POST ${to} /api/collab/versions/v2/restore`);
  view.unmount();
}
async function useAudit(workflowId: string, to: Sent['to']) {
  const view = render(<AuditLog workflowId={workflowId} isOpen onClose={() => undefined} />);
  await arrived(`GET ${to} /api/collab/workflows/${workflowId}/audit`);
  press('Export CSV');
  await arrived(`GET ${to} /api/collab/workflows/${workflowId}/audit/export`);
  view.unmount();
}
async function useShare(workflowId: string, to: Sent['to']) {
  const view = render(<ShareDialog workflowId={workflowId} isOpen onClose={() => undefined} />);
  await arrived(`GET ${to} /api/collab/shares/${workflowId}`);
  fireEvent.change(screen.getByPlaceholderText(/user id/i), { target: { value: 'secret@example.org' } });
  press('Invite');
  await arrived(`POST ${to} /api/collab/share`);
  fireEvent.click(await screen.findByRole('button', { name: 'Revoke' }));
  await arrived(`DELETE ${to} /api/collab/share/s-lin`);
  view.unmount();
}
const person = (workflow_id: string, user_id: string, name: string): LivePresenceUser => ({
  session_id: `${workflow_id}-${user_id}`, user_id, name, color: '#123456', role: 'editor', workflow_id,
});

describe('while a session at a host on another machine is open', () => {
  it('nothing about another tab goes to that host, and the own backend gets nothing of that host', async () => {
    await useVersions('private-1', 'own');
    await useAudit('private-1', 'own');
    await useShare('private-1', 'own');
    expect(sent.filter(request => request.to === 'tunnel')).toEqual([]);
    expect(new Set(sent.map(request => request.token))).toEqual(new Set(['OWN']));
  });

  it('everything about the joined workflow goes to that host, with the token it issued', async () => {
    await useVersions('room-1', 'tunnel');
    await useAudit('room-1', 'tunnel');
    await useShare('room-1', 'tunnel');
    expect(sent.filter(request => request.to === 'own')).toEqual([]);
    expect(new Set(sent.map(request => request.token))).toEqual(new Set(['GUEST']));
  });

  it('the people list asks that host about the joined workflow, and nobody about the others', async () => {
    render(
      <UserList
        users={[person('private-1', 'guest-1', 'Grace'), person('room-1', 'guest-1', 'Grace'), person('room-1', 'lin', 'Lin'), person('their-other', 'lin', 'Lin')]}
        currentUserId="guest-1"
        currentWorkflowId="room-1"
      />,
    );
    fireEvent.click(await screen.findByTitle('Manage access'));
    expect(requests()).toEqual(['GET tunnel /api/collab/shares/room-1']);
    // The role of somebody elsewhere is the one the list of people came with.
    expect(within(screen.getAllByRole('menuitem').find(row => row.textContent?.includes('their-other'))!).getByText('Editor')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('menuitem', { name: 'Make editor' }));
    await arrived('POST tunnel /api/collab/share');
    fireEvent.click(await screen.findByTitle('Manage access'));
    fireEvent.click(screen.getByRole('menuitem', { name: 'Kick user' }));
    await arrived('DELETE tunnel /api/collab/share/s-lin');
    expect(JSON.stringify(sent)).not.toMatch(/private-1|their-other|"own"/);
  });

  it('Share offers no address of this page for a tab that has no room there, and the invitation for the joined one', () => {
    const { rerender } = render(<ShareDialog workflowId="private-1" isOpen onClose={() => undefined} />);
    expect(screen.queryByText(/localhost/)).not.toBeInTheDocument();
    expect(screen.queryByText(/This local link works only/)).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Copy' })).not.toBeInTheDocument();
    rerender(<ShareDialog workflowId="room-1" isOpen onClose={() => undefined} />);
    expect(document.querySelector('.share-link')).toHaveTextContent(encodeURIComponent(TUNNEL));
  });
});

it('without such a session everybody in the list is asked about at the own backend', async () => {
  setCollabHost(null);
  store.set(collabSessionAtom, { ...IDLE_COLLAB_SESSION, status: 'active' });
  render(<UserList users={[person('mine', 'u_1', 'Ada'), person('another', 'lin', 'Lin')]} currentUserId="u_1" currentWorkflowId="mine" />);
  await waitFor(() => expect(requests()).toEqual(['GET own /api/collab/shares/mine', 'GET own /api/collab/shares/another']));
});
