import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { Awareness, applyAwarenessUpdate, encodeAwarenessUpdate } from 'y-protocols/awareness';
import * as Y from 'yjs';
import { attachAwareness } from '../collab/awarenessStore';
import CollabBadge from '../collab/CollabBadge';
import { rightDockAtom } from '../features/layout/dockLayout';
import { activeModalAtom, openModal } from '../features/modals/modalRegistry';
import { setLanguage } from '../i18n';
import { authUserAtom, cloudConfigAtom, requestedWorkflowIdAtom, type CloudConfig } from '../state/appAtoms';
import {
  collabConnectionAtom, collabPresenceAtom, collabRequestsAtom, collabRoom, collabSessionAtom, collabUnansweredAtom,
  IDLE_COLLAB_SESSION, NO_COLLAB_CONNECTION, type CollabConnection, type CollabRoomSync,
} from '../state/collabSession';
import { installTestCommands, type TestCommands } from './helpers/commands';

const transport = vi.hoisted(() => ({ COLLAB_TRANSPORT: 'local' as 'local' | 'cloud', CLOUD_COLLAB_HOST: '', ROOM_PROTOCOL: 2 }));
vi.mock('../collab/config', () => transport);
vi.mock('../api/client', () => ({
  ApiError: class ApiError extends Error {},
  apiGet: vi.fn().mockResolvedValue({ shares: [] }),
  apiPost: vi.fn().mockResolvedValue({}),
  apiDelete: vi.fn().mockResolvedValue({}),
}));

const store = getDefaultStore();
const inSession = (connection: Partial<CollabConnection> = {}) => {
  store.set(collabSessionAtom, { ...IDLE_COLLAB_SESSION, status: 'active' });
  store.set(collabConnectionAtom, { ...NO_COLLAB_CONNECTION, sessionId: 's-me', ...connection });
};
const badge = () => document.querySelector<HTMLElement>('.collab-badge')!;
const label = () => badge().querySelector('.collab-badge-label');
const menuItems = () => screen.getAllByRole('menuitem').map(item => item.textContent);
const hostedEditor = { editorMode: true, user: { id: 'u' }, accountUrl: null } as unknown as CloudConfig;

let commands: TestCommands;
let detach: (() => void) | null = null;
/** Opens a room with `names` in it besides this person. */
function roomWith(...names: string[]) {
  const awareness = new Awareness(new Y.Doc());
  detach = attachAwareness(awareness, { id: 'me', name: 'Me', color: '#111', sessionId: 's-me', workflowId: 'workflow-1' });
  for (const name of names) {
    const remote = new Awareness(new Y.Doc());
    remote.setLocalState({ user: { id: name, name, color: '#7c3aed', sessionId: `s-${name}`, workflowId: 'workflow-1' }, cursor: null, selection: { nodeIds: [] } });
    applyAwarenessUpdate(awareness, encodeAwarenessUpdate(remote, [remote.clientID]), 'remote');
  }
}

/** The people list loads the first time it is opened. */
const pressActiveUsers = () => act(async () => {
  fireEvent.click(screen.getByRole('menuitem', { name: 'Active users' }));
  await import('../collab/UserList');
});

beforeEach(async () => {
  await setLanguage('en');
  transport.COLLAB_TRANSPORT = 'local';
  store.set(collabSessionAtom, IDLE_COLLAB_SESSION);
  store.set(collabConnectionAtom, NO_COLLAB_CONNECTION);
  store.set(collabPresenceAtom, []);
  store.set(collabRequestsAtom, []);
  store.set(requestedWorkflowIdAtom, null);
  store.set(cloudConfigAtom, null);
  store.set(authUserAtom, null);
  store.set(activeModalAtom, null);
  store.set(rightDockAtom, null);
  commands = installTestCommands({ services: { openDialog: dialog => { if (dialog === 'versions' || dialog === 'audit') openModal(dialog); } } });
});
afterEach(() => {
  commands.dispose();
  cleanup();
  detach?.();
  detach = null;
});

describe('the collaboration button', () => {
  it('says Offline, never Local, with a people icon, when no session is on', () => {
    render(<CollabBadge currentWorkflowId="workflow-1" />);
    expect(badge()).toHaveAttribute('title', 'Collaboration: Collaboration disabled');
    expect(label()).toHaveTextContent('Offline');
    expect(badge().querySelector('svg')).not.toBeNull();
    expect(screen.queryByText('Local')).not.toBeInTheDocument();
    // The words take the text colour; the status colour is the dot's, from the stylesheet.
    expect(badge()).toHaveAttribute('data-tone', 'neutral');
    expect(badge().getAttribute('style')).toBeNull();
    expect(badge().querySelector('.collab-badge-dot')!.getAttribute('style')).toBeNull();
  });

  it('says Signing in, not a red Offline, while the person is asked who they are for a session', () => {
    store.set(collabSessionAtom, { ...IDLE_COLLAB_SESSION, status: 'authPending', pending: { type: 'create' } });
    render(<CollabBadge currentWorkflowId="workflow-1" />);
    expect(label()).toHaveTextContent('Signing in');
    expect(badge()).toHaveAttribute('data-tone', 'progress');
    act(() => store.set(collabSessionAtom, { ...IDLE_COLLAB_SESSION, status: 'joining' }));
    expect(label()).toHaveTextContent('Joining');
    expect(badge()).toHaveAttribute('data-tone', 'progress');
  });

  it('says the session ended when its host ended it, until the next one is asked for', () => {
    store.set(collabSessionAtom, { ...IDLE_COLLAB_SESSION, endedByHost: true });
    render(<CollabBadge currentWorkflowId="workflow-1" />);
    expect(label()).toHaveTextContent('Session ended');
    expect(badge()).toHaveAttribute('title', 'Collaboration: The host ended the session');
    fireEvent.click(badge());
    expect(screen.getByRole('menuitem', { name: 'Create collaboration link' })).toBeInTheDocument();
  });

  it('says that a question about the workflow waits for an answer, and asks it again', () => {
    const askAgain = vi.fn();
    collabRoom.current = { askAgain } as unknown as CollabRoomSync;
    inSession({ connected: true, synced: true });
    store.set(collabUnansweredAtom, ['workflow-1']);
    render(<CollabBadge currentWorkflowId="workflow-1" />);
    expect(label()).toHaveTextContent('Answer needed');
    expect(badge()).toHaveAttribute('data-tone', 'warning');
    fireEvent.click(badge());
    fireEvent.click(screen.getByRole('menuitem', { name: 'Answer the question' }));
    expect(askAgain).toHaveBeenCalledTimes(1);
    collabRoom.current = null;
    store.set(collabUnansweredAtom, []);
  });

  it('says Live and how many are in the room once its content has arrived', () => {
    roomWith('Ada', 'Lin');
    inSession({ connected: true, synced: true });
    render(<CollabBadge currentWorkflowId="workflow-1" />);
    expect(badge()).toHaveAttribute('title', 'Collaboration: Connected');
    expect(label()).toHaveTextContent('Live · 3');

    // The backend's list is read now and then: it adds the people it knows of (in another
    // room, say) and never hides someone the room itself shows, such as Lin who has just joined.
    const person = (id: string, workflow = 'workflow-1') => (
      { session_id: `s-${id}`, user_id: id, name: id, color: '#0d9488', role: 'editor' as const, workflow_id: workflow }
    );
    act(() => store.set(collabPresenceAtom, [person('me'), person('Ada'), person('Kim', 'workflow-2')]));
    expect(label()).toHaveTextContent('Live · 4');
  });

  it("shows the room's connection, in this order: ended by an error, offline, reconnecting, syncing, live", () => {
    inSession({ error: 'Unauthorized' });
    render(<CollabBadge currentWorkflowId="workflow-1" />);
    expect(badge()).toHaveAttribute('title', 'Collaboration: Unauthorized');
    expect(label()).toHaveTextContent('Offline');

    // The browser is offline: the retry and its error are beside the point.
    act(() => inSession({ offline: true, connecting: true, error: 'WebSocket connection error', reconnectAttempt: 2 }));
    expect(badge()).toHaveAttribute('title', 'Collaboration: Offline - changes saved locally');

    act(() => inSession({ connecting: true, error: 'WebSocket connection error', reconnectAttempt: 2 }));
    expect(badge()).toHaveAttribute('title', 'Collaboration: Reconnecting (attempt 2)');
    expect(label()).toHaveTextContent('Reconnecting (2)');
    expect(badge().querySelector('.collab-badge-dot')).toHaveClass('is-pulsing');

    act(() => inSession({ connected: true }));
    expect(label()).toHaveTextContent('Syncing');
    act(() => inSession({ connected: true, synced: true }));
    expect(label()).toHaveTextContent('Live · 1');
  });

  it('shows the same connection states in the hosted editor, where the idle and the offline labels differ', () => {
    transport.COLLAB_TRANSPORT = 'cloud';
    store.set(cloudConfigAtom, hostedEditor);
    render(<CollabBadge currentWorkflowId="workflow-1" />);
    expect(label()).toHaveTextContent('Cloud');

    act(() => inSession({ connecting: true, reconnectAttempt: 1 }));
    expect(label()).toHaveTextContent('Reconnecting (1)');
    // Nothing of a hosted session is stored on this computer: what is written
    // while the line is down waits in the page.
    act(() => inSession({ offline: true }));
    expect(badge()).toHaveAttribute(
      'title', 'Collaboration: Offline - your changes are sent when the connection is back. Keep this page open.',
    );
    act(() => inSession({ error: 'Your access to this shared workflow has ended. Ask for a new link.' }));
    expect(badge()).toHaveAttribute('title', 'Collaboration: Your access to this shared workflow has ended. Ask for a new link.');
    act(() => inSession({ connected: true, synced: true }));
    expect(label()).toHaveTextContent('Live · 1');
  });

  it('says it in Spanish too', async () => {
    transport.COLLAB_TRANSPORT = 'cloud';
    store.set(cloudConfigAtom, hostedEditor);
    await setLanguage('es');
    render(<CollabBadge currentWorkflowId="workflow-1" />);
    act(() => inSession({ offline: true }));
    expect(badge()).toHaveAttribute(
      'title', 'Colaboración: Sin conexión: tus cambios se envían cuando vuelva la conexión. Mantén esta página abierta.',
    );
  });
});

describe('the collaboration menu', () => {
  it('offers to start or join while no session is on, in the active language', async () => {
    await setLanguage('es');
    store.set(requestedWorkflowIdAtom, 'workflow-1');
    render(<CollabBadge currentWorkflowId="workflow-1" />);
    expect(badge()).toHaveAttribute('title', 'Colaboración: Enlace de colaboración listo');
    expect(label()).toHaveTextContent('Unirse');

    fireEvent.click(badge());
    expect(screen.getByRole('menu')).toBeInTheDocument();
    expect(screen.getByText('Modo sin conexión activo. Inicia una sala temporal o únete desde un enlace compartido de BioNodulo.')).toBeInTheDocument();
    // Comments are kept with the workflow, in a session or not.
    expect(screen.getByRole('menuitem', { name: 'Comentarios' })).toBeEnabled();
    // So are versions and the audit log.
    expect(screen.getByRole('menuitem', { name: 'Versiones' })).toBeEnabled();
    expect(screen.getByRole('menuitem', { name: 'Registro de auditoría' })).toBeEnabled();
    expect(screen.getByRole('menuitem', { name: 'Ajustes de colaboración' })).toBeEnabled();

    fireEvent.click(screen.getByRole('menuitem', { name: 'Crear enlace de colaboración' }));
    expect(store.get(collabRequestsAtom)).toEqual([{ type: 'create' }]);
    expect(screen.queryByRole('menu')).not.toBeInTheDocument();

    fireEvent.click(badge());
    fireEvent.click(screen.getByRole('menuitem', { name: 'Unirse a colaboración' }));
    expect(store.get(collabRequestsAtom)).toEqual([{ type: 'create' }, { type: 'join', target: undefined }]);
  });

  it('opens the dialogs, the comments and the people of a session on the local transport', async () => {
    roomWith('Ada');
    store.set(authUserAtom, { id: 'me', name: 'Me', color: '#111' });
    inSession({ connected: true, synced: true });
    store.set(collabSessionAtom, { ...store.get(collabSessionAtom), invite: { workflowId: 'workflow-1', inviteToken: 'inv' } });
    render(<CollabBadge currentWorkflowId="workflow-1" workflowNames={{ 'workflow-1': 'Assembly' }} />);

    fireEvent.click(badge());
    expect(menuItems()).toEqual([
      'Share workflow', 'Active users2', 'Comments', 'Versions', 'Audit log', 'Stop collaboration', 'Collaboration settings',
    ]);
    expect(screen.getByText(/workflow=workflow-1&invite=inv/)).toBeInTheDocument();

    // The people list opens inside the menu and is filled from the room's presence.
    // Who is in the workflow on screen needs no workflow name under them.
    await pressActiveUsers();
    expect(screen.getByRole('menu')).toBeInTheDocument();
    expect(screen.getByText('Ada')).toBeInTheDocument();
    expect(screen.getByText('Me (You)')).toBeInTheDocument();
    expect(screen.queryByText('Assembly')).toBeNull();
    // Someone in another workflow is said to be there.
    act(() => store.set(collabPresenceAtom, [
      { session_id: 's-kim', user_id: 'kim', name: 'Kim', color: '#0d9488', role: 'editor', workflow_id: 'workflow-2' },
    ]));
    expect(screen.getByText('In Workflow workflow-2')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('menuitem', { name: 'Versions' }));
    expect(store.get(activeModalAtom)?.id).toBe('versions');
    fireEvent.click(badge());
    fireEvent.click(screen.getByRole('menuitem', { name: 'Audit log' }));
    expect(store.get(activeModalAtom)?.id).toBe('audit');
    fireEvent.click(badge());
    fireEvent.click(screen.getByRole('menuitem', { name: 'Comments' }));
    expect(store.get(rightDockAtom)).toBe('comments');
    fireEvent.click(badge());
    fireEvent.click(screen.getByRole('menuitem', { name: 'Stop collaboration' }));
    expect(store.get(collabRequestsAtom)).toEqual([{ type: 'leave' }]);
  });

  it('offers an invitation to the team to a cloud account of the desktop app, and not to a name', () => {
    const desktop = { editorMode: false, user: null, accountUrl: 'https://website.test' } as unknown as CloudConfig;
    const invites = () => {
      fireEvent.click(badge());
      const offered = screen.queryByRole('menuitem', { name: 'Invite collaborator' }) !== null;
      fireEvent.click(badge());
      return offered;
    };
    store.set(cloudConfigAtom, desktop);
    store.set(authUserAtom, { id: 'u', name: 'Me', color: '#111', kind: 'account' });
    render(<CollabBadge currentWorkflowId="workflow-1" />);
    expect(invites()).toBe(true);
    act(() => store.set(authUserAtom, { id: 'u', name: 'Me', color: '#111', kind: 'guest' }));
    expect(invites()).toBe(false);
    act(() => {
      store.set(authUserAtom, { id: 'u', name: 'Me', color: '#111', kind: 'account' });
      store.set(cloudConfigAtom, { ...desktop, accountUrl: null });
    });
    expect(invites()).toBe(false);
  });

  it('offers the versions and the audit log of a cloud workflow too', async () => {
    transport.COLLAB_TRANSPORT = 'cloud';
    store.set(cloudConfigAtom, hostedEditor);
    store.set(authUserAtom, { id: 'u', name: 'Me', color: '#111' });
    roomWith('Ada');
    inSession({ connected: true, synced: true });
    render(<CollabBadge currentWorkflowId="workflow-1" />);

    fireEvent.click(badge());
    expect(menuItems()).toEqual([
      'Invite collaborator', 'Share workflow', 'Active users2', 'Comments', 'Versions', 'Audit log', 'Stop collaboration', 'Collaboration settings',
    ]);
    await pressActiveUsers();
    expect(screen.getByText('Ada')).toBeInTheDocument();
    expect(screen.queryByText('No live collaboration sessions')).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('menuitem', { name: 'Invite collaborator' }));
    expect(store.get(activeModalAtom)?.id).toBe('invite');
  });

  it('leads to the links of a cloud workflow also while no session is on, and to none of a room that is not open', () => {
    transport.COLLAB_TRANSPORT = 'cloud';
    store.set(cloudConfigAtom, hostedEditor);
    const { unmount } = render(<CollabBadge currentWorkflowId="workflow-1" />);
    fireEvent.click(badge());
    fireEvent.click(screen.getByRole('menuitem', { name: 'Share workflow' }));
    expect(store.get(activeModalAtom)?.id).toBe('share');
    unmount();

    transport.COLLAB_TRANSPORT = 'local';
    store.set(cloudConfigAtom, null);
    render(<CollabBadge currentWorkflowId="workflow-1" />);
    fireEvent.click(badge());
    expect(menuItems()).not.toContain('Share workflow');
  });

  it('opens plain every time: the people list of the last opening is closed again, however the menu was closed', async () => {
    roomWith('Ada');
    inSession({ connected: true, synced: true });
    render(<CollabBadge currentWorkflowId="workflow-1" />);
    const peopleList = () => document.querySelector('.collab-user-list');
    const openPeople = async () => {
      fireEvent.click(badge());
      expect(peopleList()).toBeNull();
      // One press on "Active users" shows the people; it never has to be pressed twice.
      await pressActiveUsers();
      expect(peopleList()).toHaveTextContent('Ada');
    };

    await openPeople();
    fireEvent.keyDown(document.activeElement!, { key: 'Escape' });
    expect(screen.queryByRole('menu')).not.toBeInTheDocument();

    await openPeople();
    fireEvent.click(badge());
    expect(screen.queryByRole('menu')).not.toBeInTheDocument();

    await openPeople();
    fireEvent.mouseDown(document.body);
    expect(screen.queryByRole('menu')).not.toBeInTheDocument();

    await openPeople();
    fireEvent.click(screen.getByRole('menuitem', { name: 'Comments' }));
    expect(screen.queryByRole('menu')).not.toBeInTheDocument();

    // A second press on "Active users" folds it and leaves the menu open.
    await openPeople();
    fireEvent.click(screen.getByRole('menuitem', { name: 'Active users' }));
    expect(peopleList()).toBeNull();
    expect(screen.getByRole('menu')).toBeInTheDocument();
  });

  it('lets the arrow keys go through the people as through the other rows of the menu', async () => {
    roomWith('Ada');
    inSession({ connected: true, synced: true });
    render(<CollabBadge currentWorkflowId="workflow-1" />);
    fireEvent.click(badge());
    const activeUsers = screen.getByRole('menuitem', { name: 'Active users' });
    await pressActiveUsers();
    activeUsers.focus();
    fireEvent.keyDown(activeUsers, { key: 'ArrowDown' });
    const people = within(screen.getByRole('group', { name: 'Active users' })).getAllByRole('menuitem');
    expect(people.length).toBeGreaterThan(0);
    expect(people[0]).toHaveFocus();
    expect(people.map(person => person.textContent).join(' ')).toContain('Ada');
  });

  it('does not bring the people list back in the next session when the last one ended with it open', async () => {
    roomWith('Ada');
    inSession({ connected: true, synced: true });
    render(<CollabBadge currentWorkflowId="workflow-1" />);
    fireEvent.click(badge());
    await pressActiveUsers();
    expect(document.querySelector('.collab-user-list')).not.toBeNull();

    // The session ends from elsewhere (the settings, the host) while the menu is open.
    act(() => store.set(collabSessionAtom, IDLE_COLLAB_SESSION));
    expect(screen.getByRole('menuitem', { name: 'Create collaboration link' })).toBeInTheDocument();
    expect(document.querySelector('.collab-user-list')).toBeNull();

    act(() => inSession({ connected: true, synced: true }));
    expect(screen.getByRole('menuitem', { name: 'Active users' })).toBeInTheDocument();
    expect(document.querySelector('.collab-user-list')).toBeNull();
  });

  it('closes on Escape and gives the focus back to the button', () => {
    render(<CollabBadge currentWorkflowId="workflow-1" />);
    badge().focus();
    fireEvent.click(badge());
    expect(badge()).toHaveAttribute('aria-expanded', 'true');
    fireEvent.keyDown(document.activeElement!, { key: 'Escape' });
    expect(screen.queryByRole('menu')).not.toBeInTheDocument();
    expect(badge()).toHaveFocus();
  });
});
