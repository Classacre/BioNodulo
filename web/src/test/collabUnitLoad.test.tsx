// The collaboration unit is loaded the first time a session is asked for. A
// load that fails is shown with an error that can be closed, and the next
// request asks for the unit's code again: React keeps a lazy component's
// rejected import, so the shell makes the component anew.

import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { LazySurface } from '../components/layout/ErrorBoundary';
import { authUserAtom, cloudConfigAtom, showAuthDialogAtom, type CloudConfig } from '../state/appAtoms';
import {
  collabConnectionAtom, collabRequestsAtom, collabSessionAtom, dismissCollab, IDLE_COLLAB_SESSION, requestCollab,
  useCollabUnit, useCollabWanted,
} from '../state/collabSession';
import type { Workflow } from '../types';
import '../i18n';

// The unit's code as the dynamic import fetches it: refused while `failing`
// is set (a file that could not be fetched), the real module otherwise.
// Vitest hands the import its own error for a refused module, so the dialog
// is the general one of a surface that failed, not the one for a stale file.
const unitCode = vi.hoisted(() => ({ failing: false, fetches: 0 }));
vi.mock('../collab/CollabLayer', async importOriginal => {
  unitCode.fetches += 1;
  if (unitCode.failing) throw new TypeError('Failed to fetch dynamically imported module: /assets/CollabLayer.js');
  return importOriginal();
});
vi.mock('../collab/useCollab', () => ({
  useCollab: () => ({
    room: null, localSessionId: 'session-me', connected: false, connecting: false, synced: false,
    offline: false, error: null, reconnectAttempt: 0,
  }),
}));
vi.mock('../hooks/collab/useCollabPolling', () => ({ useCollabPolling: () => undefined }));
vi.mock('../collab/config', () => ({ COLLAB_TRANSPORT: 'cloud', CLOUD_COLLAB_HOST: 'rooms.example' }));
vi.mock('../api/client', () => ({
  ApiError: class extends Error {},
  apiPost: vi.fn(async () => ({})), apiGet: vi.fn(async () => ({})), apiDelete: vi.fn(async () => ({})),
}));
vi.mock('../state/logging', () => ({ logError: vi.fn() }));
vi.mock('../settings/store', () => ({ useSettingsReady: () => true, getSetting: () => false, setSetting: () => undefined }));

const store = getDefaultStore();
const tab: Workflow = { id: 'wf', version: '2.0', app: 'bionodulo', name: 'Shared', description: '', nodes: [], edges: [], groups: [] };

/** The unit as the shell mounts it: only while it is wanted, behind a closable error. */
function Host() {
  const wanted = useCollabWanted();
  const { Unit, dismiss } = useCollabUnit();
  if (!wanted) return <span>no collaboration</span>;
  return (
    <LazySurface name="Collaboration" onClose={dismiss}>
      <Unit
        workflowId="wf" workflowName="Shared" openWorkflowIds="wf"
        getTabs={() => ({ workflows: [tab], activeIndex: 0, unsaved: new Set<string>() })}
        updateTab={vi.fn()} applyRemoteTab={vi.fn()} addTab={vi.fn()} showTab={vi.fn()}
        openCloudWorkflow={vi.fn(async () => true)} setSharedWorkflow={vi.fn()} frameWorkflow={vi.fn()}
      />
    </LazySurface>
  );
}

afterEach(() => act(() => dismissCollab()));

describe('a collaboration unit whose code could not be loaded', () => {
  it('shows an error that can be closed, after which nothing is pending and the next request loads the code again', async () => {
    store.set(cloudConfigAtom, { editorMode: true, cloudMode: false, user: { id: 'user-1' } } as unknown as CloudConfig);
    store.set(authUserAtom, { id: 'user-1', name: 'Ada', color: '#123456' });
    const errors = vi.spyOn(console, 'error').mockImplementation(() => undefined);
    unitCode.failing = true;
    render(<Host />);
    expect(screen.getByText('no collaboration')).toBeInTheDocument();

    act(() => requestCollab({ type: 'create' }));
    const dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveTextContent('Collaboration');
    expect(unitCode.fetches).toBe(1);

    unitCode.failing = false;
    fireEvent.click(screen.getByText('Close'));
    await waitFor(() => expect(screen.getByText('no collaboration')).toBeInTheDocument());
    expect(store.get(collabRequestsAtom)).toEqual([]);
    expect(store.get(collabSessionAtom)).toEqual(IDLE_COLLAB_SESSION);
    expect(store.get(showAuthDialogAtom)).toBe(false);

    // The next request fetches the code again, and the unit runs.
    act(() => store.set(collabSessionAtom, { ...IDLE_COLLAB_SESSION, status: 'active' }));
    // The first load of the real unit is slow in a test: its modules are transformed then.
    await waitFor(() => expect(store.get(collabConnectionAtom).sessionId).toBe('session-me'), { timeout: 15000 });
    expect(unitCode.fetches).toBe(2);
    expect(screen.queryByRole('dialog')).toBeNull();
    errors.mockRestore();
  }, 20000);
});
