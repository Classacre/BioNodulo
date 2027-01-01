// The Versions dialog: what it lists and says, in every state it can be in, and
// what its buttons ask of the store. The store itself is a stand-in here
// (versionStores.test.tsx, versionsInSession.test.tsx).
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { WorkflowVersion } from '@bionodulo/contract';
import AuditLogDialog from '../features/auditLog/AuditLogDialog';
import VersionsDialog from '../features/versions/VersionsDialog';
import { VersionRefusedError, type VersionsOf, type VersionStore } from '../features/versions/versionStores';
import { setLanguage } from '../i18n';
import { cloudConfigAtom } from '../state/appAtoms';
import { collabRoom, type CollabRoomSync } from '../state/collabSession';
import { getDialogSnapshot, resolveDialog } from '../state/dialogs';
import { dismissAllNotifications, getNotificationsSnapshot } from '../state/notifications';
import type { Workflow } from '../types';

const kept = vi.hoisted(() => ({ of: null as unknown }));
vi.mock('../features/versions/versionStores', async importOriginal => ({
  ...await importOriginal<object>(), versionsOf: () => kept.of,
}));
vi.mock('../state/logging', () => ({ logError: vi.fn() }));

const NOW = new Date(2026, 11, 26, 15, 0);
const at = (day: number, hour: number, minute = 0, month = 11, year = 2026) => new Date(year, month, day, hour, minute).toISOString();
const version = (id: string, savedAt: string, more: Partial<WorkflowVersion> = {}): WorkflowVersion => (
  { id, name: null, automatic: true, savedAt, savedBy: null, nodeCount: 2, edgeCount: 1, ...more });
const workflow: Workflow = {
  id: 'wf', version: '2.0', app: 'bionodulo', name: 'Mine', description: '', edges: [], outputs: {},
  nodes: [{ id: 'a', type: 'fastqc', position: [0, 0], params: { threads: 2 } }],
};

let store: { [K in keyof VersionStore]: ReturnType<typeof vi.fn> };
const onClose = vi.fn();
const openAnswering = (list: VersionStore['list'], more: Partial<Extract<VersionsOf, { readOnly: boolean }>> = {}) => {
  store.list.mockImplementation(list);
  kept.of = { store, readOnly: false, ...more };
  return render(<VersionsDialog workflow={workflow} objectInfo={{}} onClose={onClose} />);
};
const open = (versions: WorkflowVersion[] = [], more: Partial<Extract<VersionsOf, { readOnly: boolean }>> = {}) => (
  openAnswering(async () => versions, more));
const rows = () => [...document.querySelectorAll<HTMLElement>('.version-row')];
const press = (name: string, within_: HTMLElement = document.body) => act(async () => {
  fireEvent.click(within(within_).getAllByRole('button', { name })[0]);
});
const answer = (value: boolean | string | null) => act(async () => { resolveDialog(getDialogSnapshot()[0].id, value); });
const said = () => getNotificationsSnapshot().map(notice => notice.title);

beforeEach(async () => {
  vi.useFakeTimers({ now: NOW, toFake: ['Date'] });
  await setLanguage('en');
  store = {
    list: vi.fn(async () => []), read: vi.fn(async () => ({ nodes: [], edges: [] })), save: vi.fn(async () => undefined),
    rename: vi.fn(async () => undefined), remove: vi.fn(async () => undefined), restore: vi.fn(async () => true),
  };
  onClose.mockReset();
  dismissAllNotifications();
  getDefaultStore().set(cloudConfigAtom, null);
});
afterEach(() => {
  collabRoom.current = null;
  for (const dialog of getDialogSnapshot()) resolveDialog(dialog.id, null);
  vi.restoreAllMocks();
  vi.useRealTimers();
});

describe('the list', () => {
  it('stands by day, with the time, the person, the name and the size of each', async () => {
    open([
      version('v1', at(26, 10, 2), { savedBy: 'Ada', nodeCount: 1 }), version('v2', at(26, 9)),
      version('v3', at(25, 23, 59), { name: 'Before the review', savedBy: 'Grace' }),
      version('v4', at(3, 8)), version('v5', at(3, 8, 0, 2, 2025)),
    ]);
    await screen.findByText('Before the review');
    expect([...document.querySelectorAll('.version-day')].map(day => day.textContent)).toEqual([
      'Today', 'Yesterday', 'Thursday, December 3', 'March 3, 2025']);
    expect(rows()[0]).toHaveTextContent(/Automatic version10:02\sAMAda1 node, 1 link/);
    expect(rows()[2]).toHaveTextContent(/Before the review11:59\sPMGrace2 nodes, 1 link/);
    expect(rows()[2].querySelector('.version-kind')).toHaveClass('is-named');
  });

  it('is in the active language', async () => {
    await setLanguage('es');
    open([version('v1', at(26, 10, 2))]);
    expect(await screen.findByRole('dialog', { name: 'Versiones' })).toBeInTheDocument();
    expect(screen.getByText('Hoy')).toBeInTheDocument();
    expect(rows()[0]).toHaveTextContent('Versión automática10:022 nodos, 1 enlace');
    for (const name of ['Guardar con un nombre', 'Comparar con ahora', 'Restaurar', 'Ponerle un nombre', 'Eliminar', 'Cerrar']) {
      expect(screen.getByRole('button', { name })).toBeEnabled();
    }
    expect(screen.queryByText(/versions\./)).not.toBeInTheDocument();
  });

  it('says that it loads, and that there are none', async () => {
    let give: (list: WorkflowVersion[]) => void = () => undefined;
    openAnswering(() => new Promise(resolve => { give = resolve; }));
    expect(screen.getByRole('status')).toHaveTextContent('Loading the versions...');
    expect(screen.getByRole('button', { name: 'Save with a name' })).toBeDisabled();
    await act(async () => { give([]); });
    expect(screen.getByText(/No versions yet/)).toBeInTheDocument();
  });

  it('says why it could not be read and reads it on Retry, and by itself when the line is back', async () => {
    const answers = [new Error('HTTP 500'), new TypeError('Failed to fetch')];
    openAnswering(async () => {
      const refusal = answers.shift();
      if (refusal) throw refusal;
      return [version('v1', at(26, 9))];
    });
    expect(await screen.findByRole('alert')).toHaveTextContent('The versions could not be loaded.');
    await press('Retry');
    expect(screen.getByRole('alert')).toHaveTextContent('The versions could not be reached.');
    await act(async () => { window.dispatchEvent(new Event('online')); });
    expect(rows()).toHaveLength(1);
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('says of a cloud workflow that the person is offline', async () => {
    getDefaultStore().set(cloudConfigAtom, { editorMode: true } as never);
    vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(false);
    openAnswering(async () => { throw new TypeError('Failed to fetch'); });
    expect(await screen.findByRole('alert')).toHaveTextContent('You are offline.');
    expect(screen.getByRole('button', { name: 'Save with a name' })).toBeDisabled();
  });

  it.each([['unsaved', /not saved in your account yet/], ['guest', /belongs to the team that shared it/]] as const)(
    'explains why a workflow has none to show: %s', async (why, words) => {
      getDefaultStore().set(cloudConfigAtom, { editorMode: true } as never);
      kept.of = { store: null, why };
      render(<VersionsDialog workflow={workflow} objectInfo={{}} onClose={onClose} />);
      expect(screen.getByText(words)).toBeInTheDocument();
      expect(screen.queryByRole('button', { name: 'Save with a name' })).not.toBeInTheDocument();
    });

  it('lets who may only view the session compare, and nothing else', async () => {
    open([version('v1', at(26, 9), { name: 'Mine' })], { readOnly: true });
    await screen.findByText('Mine');
    expect(screen.getByText(/only view this session/)).toBeInTheDocument();
    expect(within(rows()[0]).getAllByRole('button').map(button => button.textContent)).toEqual(['Compare with now']);
    expect(screen.queryByRole('button', { name: 'Save with a name' })).not.toBeInTheDocument();
    await press('Compare with now');
    expect(screen.queryByRole('button', { name: 'Restore this version' })).not.toBeInTheDocument();
  });
});

describe('the buttons', () => {
  it('keep the workflow under a name, offering the time as one, and show it in the list', async () => {
    open();
    await screen.findByText(/No versions yet/);
    await press('Save with a name');
    expect(getDialogSnapshot()[0]).toMatchObject({ kind: 'prompt', title: 'Save with a name', defaultValue: expect.stringMatching(/Dec 26, 2026, 3:00/) });
    store.list.mockResolvedValue([version('v1', at(26, 15), { name: 'Mine', automatic: false })]);
    await answer(`  ${'Mine'.padEnd(200, 'x')}`);
    expect(store.save).toHaveBeenCalledWith('Mine'.padEnd(120, 'x'));
    expect(await screen.findByText('Mine')).toBeInTheDocument();
    // Without a name, or closed, nothing is kept.
    for (const nothing of ['   ', null]) {
      await press('Save with a name');
      await answer(nothing);
    }
    expect(store.save).toHaveBeenCalledOnce();
  });

  it('say that a hundred names are enough before asking for one more', async () => {
    open([version('auto', at(26, 10)), ...Array.from({ length: 100 }, (_, index) => version(`v${index}`, at(26, 9), { name: `Version ${index}` }))]);
    await screen.findByText('Version 0');
    await press('Save with a name');
    expect(screen.getByRole('alert')).toHaveTextContent('at most 100 versions with a name');
    await press('Give it a name', rows()[0]);
    expect(getDialogSnapshot()).toEqual([]);
    // Another word for one that has a name takes no place.
    await press('Rename', rows()[1]);
    await answer('Another word');
    expect(store.rename).toHaveBeenCalledWith('v0', 'Another word');
  });

  it('delete a version after a question that names it', async () => {
    open([version('v1', at(26, 9), { name: 'Mine' })]);
    await screen.findByText('Mine');
    await press('Delete');
    expect(getDialogSnapshot()[0]).toMatchObject({ kind: 'confirm', tone: 'danger', message: expect.stringContaining('"Mine"') });
    await answer(false);
    expect(store.remove).not.toHaveBeenCalled();
    await press('Delete');
    store.list.mockResolvedValue([]);
    await answer(true);
    expect(store.remove).toHaveBeenCalledWith('v1');
    expect(await screen.findByText(/No versions yet/)).toBeInTheDocument();
  });

  it('restore at once, close, and say how to go back', async () => {
    open([version('v1', at(26, 9))]);
    await waitFor(() => expect(rows()).toHaveLength(1));
    await press('Restore');
    expect(getDialogSnapshot()).toEqual([]);
    expect(store.restore).toHaveBeenCalledWith('v1');
    expect(onClose).toHaveBeenCalledOnce();
    expect(said()).toEqual([expect.stringMatching(/^The version of Dec 26, 2026, 9:00.AM is back$/)]);
    expect(getNotificationsSnapshot()[0].message).toMatch(/^Undo takes it back/);
  });

  it('restore from the comparison, which shows what differs', async () => {
    open([version('v1', at(26, 9))]);
    await waitFor(() => expect(rows()).toHaveLength(1));
    store.read.mockResolvedValue({ nodes: [{ ...workflow.nodes[0], params: { threads: 8 } }], edges: [] });
    await press('Compare with now');
    const comparison = screen.getByRole('dialog', { name: 'Changes since this version' });
    expect(comparison).toHaveTextContent('Threads');
    await press('Restore this version', comparison);
    expect(store.restore).toHaveBeenCalledWith('v1');
    expect(onClose).toHaveBeenCalledOnce();
  });

  it('ask first when others are in the session', async () => {
    collabRoom.current = { othersPresent: () => true } as unknown as CollabRoomSync;
    open([version('v1', at(26, 9))]);
    await waitFor(() => expect(rows()).toHaveLength(1));
    await press('Restore');
    expect(getDialogSnapshot()[0]).toMatchObject({ kind: 'confirm', title: 'Restore for everyone in the session?' });
    await answer(false);
    expect(store.restore).not.toHaveBeenCalled();
    await press('Restore');
    await answer(true);
    expect(store.restore).toHaveBeenCalledOnce();
  });

  it('stay open and say why when a restore was not done', async () => {
    open([version('v1', at(26, 9))]);
    await waitFor(() => expect(rows()).toHaveLength(1));
    store.restore.mockRejectedValueOnce(new VersionRefusedError('moved')).mockRejectedValueOnce(new Error('HTTP 500')).mockResolvedValueOnce(false);
    await press('Restore');
    expect(screen.getByRole('alert')).toHaveTextContent('Somebody else changed this workflow meanwhile');
    await press('Restore');
    expect(screen.getByRole('alert')).toHaveTextContent('The version could not be restored. The workflow is as it was.');
    expect(onClose).not.toHaveBeenCalled();
    expect(said()).toEqual([]);
    await press('Restore');
    expect(said()).toEqual(['The workflow is just as it was in that version']);
  });

  it('read the list again when a version is not there any more', async () => {
    open([version('v1', at(26, 9))]);
    await waitFor(() => expect(rows()).toHaveLength(1));
    store.read.mockRejectedValue(new VersionRefusedError('gone'));
    store.list.mockResolvedValue([]);
    await press('Compare with now');
    expect(screen.getByRole('alert')).toHaveTextContent('This version is not there any more.');
    expect(rows()).toHaveLength(0);
  });
});

describe('the versions and the audit log', () => {
  it('close on Escape and by their own button, like every dialog', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ entries: [], next: null }), { status: 200 })));
    kept.of = { store, readOnly: false };
    for (const sheet of [
      <VersionsDialog key="versions" workflow={workflow} objectInfo={{}} onClose={onClose} />,
      <AuditLogDialog key="audit" workflow={workflow} objectInfo={{}} onClose={onClose} />,
    ]) {
      onClose.mockReset();
      const view = render(sheet);
      const dialog = await screen.findByRole('dialog');
      expect(dialog).toHaveAttribute('aria-modal', 'true');
      fireEvent.keyDown(dialog, { key: 'Escape' });
      expect(onClose).toHaveBeenCalledTimes(1);
      await press('Close');
      expect(onClose).toHaveBeenCalledTimes(2);
      view.unmount();
    }
    vi.unstubAllGlobals();
  });
});
