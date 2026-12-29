// Much of the editor's code loads on first use. A tab left open across a
// deploy asks for files the deploy removed, and a dropped connection fails the
// same way; the code cannot be fetched again without a reload. An action whose
// code could not be fetched says so and offers Reload, instead of doing
// nothing: a command (Save selection as snippet), a palette row, closing a
// tab from the tab strip and reopening one from Recently closed.
import { act, fireEvent, render, renderHook, screen, waitFor, within } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import type { TFunction } from 'i18next';
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { useTabStrip, type TabActions } from '../app/useTabActions';
import { executeCommandForResult } from '../commands/registry';
import { runPaletteRow, type PaletteProvider } from '../commands/paletteProviders';
import { rememberClosedTabs } from '../features/workflow/closedTabWrites';
import OpenRegistryModal from '../features/modals/OpenModal';
import i18n, { setLanguage } from '../i18n';
import { dismissAllNotifications, getNotificationsSnapshot, type NotificationRecord } from '../state/notifications';
import { openWorkflowAtom } from '../state/openTab';
import { browserStorageScopeAtom } from '../state/ownership';
import type { Workflow } from '../types';
import { installTestCommands, type TestCommands } from './helpers/commands';

const logging = vi.hoisted(() => ({ logError: vi.fn() }));
vi.mock('../state/logging', async importOriginal => ({
  ...(await importOriginal<typeof import('../state/logging')>()),
  logError: logging.logError,
}));

const chunkError = () => new TypeError('Failed to fetch dynamically imported module: https://x/assets/saveSelectionAsSnippet-abc.js');
const workflow: Workflow = { id: 'wf-open', version: '2.0', app: 'bionodulo', name: 'Open', description: '', nodes: [], edges: [], outputs: {} };

const reload = vi.fn();
let commands: TestCommands | undefined;
const unhandled: unknown[] = [];
const onUnhandled = (reason: unknown) => { unhandled.push(reason); };

beforeAll(() => setLanguage('en'));
beforeEach(() => {
  vi.stubGlobal('location', { ...window.location, reload });
  process.on('unhandledRejection', onUnhandled);
});
afterEach(() => {
  process.off('unhandledRejection', onUnhandled);
  unhandled.length = 0;
  commands?.dispose();
  commands = undefined;
  dismissAllNotifications();
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

/** The load-failed toasts on screen. */
function loadFailedToasts(): NotificationRecord[] {
  return getNotificationsSnapshot().filter(item => item.title === i18n.t('errorBoundary.loadFailedTitle'));
}

function expectOneLoadFailedToast() {
  const shown = loadFailedToasts();
  expect(shown).toHaveLength(1);
  const [toast] = shown;
  expect(toast).toMatchObject({ tone: 'error', message: i18n.t('errorBoundary.loadFailedHint'), duration: 0 });
  expect(toast.actions.map(action => action.label)).toEqual([i18n.t('errorBoundary.reload')]);
  toast.actions[0].onClick(toast.id);
  expect(reload).toHaveBeenCalledOnce();
}

describe('a command whose code cannot be fetched', () => {
  it('says so with Reload, once however often it is tried, and does not run', async () => {
    commands = installTestCommands({ hasSelection: true, services: { saveSnippet: vi.fn(() => Promise.reject(chunkError())) } });

    await expect(executeCommandForResult('workflow.saveSnippet')).resolves.toEqual({ ran: false });
    await expect(executeCommandForResult('workflow.saveSnippet')).resolves.toEqual({ ran: false });

    expectOneLoadFailedToast();
    expect(logging.logError).toHaveBeenCalledWith('command.workflow.saveSnippet', expect.any(TypeError));
  });

  it('is only logged when it fails for another reason, as before', async () => {
    commands = installTestCommands({ hasSelection: true, services: { saveSnippet: vi.fn(() => Promise.reject(new Error('disk full'))) } });

    await expect(executeCommandForResult('workflow.saveSnippet')).resolves.toEqual({ ran: false });

    expect(getNotificationsSnapshot()).toEqual([]);
    expect(logging.logError).toHaveBeenCalledWith('command.workflow.saveSnippet', expect.any(Error));
  });
});

describe('a palette row whose code cannot be fetched', () => {
  const provider = { id: 'recentlyClosed' } as PaletteProvider;

  it('says so with Reload', async () => {
    await runPaletteRow(provider, { id: 'closed.a', label: 'Reopen A', run: () => Promise.reject(chunkError()) });
    expectOneLoadFailedToast();
    expect(logging.logError).toHaveBeenCalledWith('palette.provider.recentlyClosed', expect.any(TypeError));
  });

  it('is only logged when it fails for another reason', async () => {
    await runPaletteRow(provider, { id: 'closed.a', label: 'Reopen A', run: () => Promise.reject(new Error('gone')) });
    expect(getNotificationsSnapshot()).toEqual([]);
    expect(logging.logError).toHaveBeenCalledOnce();
  });
});

describe('closing a tab from the tab strip when the close flow cannot be fetched', () => {
  it('says so with Reload and leaves no unhandled rejection', async () => {
    const actions = { closeTabs: vi.fn(() => Promise.reject(chunkError())) } as unknown as TabActions;
    const t = ((key: string) => key) as unknown as TFunction;
    const { result } = renderHook(() => useTabStrip({
      workflows: [workflow], activeIndex: 0, tabSaves: new Map(), setActiveIndex: vi.fn(), actions, t,
    }));

    await act(async () => { result.current.props.onClose(0); });
    await act(async () => { result.current.props.onCloseMany(['wf-open']); });
    await new Promise(resolve => setTimeout(resolve, 0));

    expect(actions.closeTabs).toHaveBeenCalledTimes(2);
    expectOneLoadFailedToast();
    expect(logging.logError).toHaveBeenCalledWith('workflowTabs.close', expect.any(TypeError));
    expect(unhandled).toEqual([]);
  });
});

describe('reopening a tab from Recently closed when its code cannot be fetched', () => {
  it('says so with Reload and leaves no unhandled rejection', async () => {
    const scope = { mode: 'local', storageSuffix: '.chunk-load-reopen', identity: 'chunk-load-reopen' } as const;
    rememberClosedTabs([{
      key: 'w1', id: 'w1', name: 'Closed one', index: 0, viewport: null, closedAt: Date.now(), content: true,
      workflow: { ...workflow, id: 'w1', name: 'Closed one' },
    }], scope);
    const store = getDefaultStore();
    store.set(browserStorageScopeAtom, scope);
    store.set(openWorkflowAtom, workflow);
    commands = installTestCommands({ services: { reopenClosedTab: vi.fn(() => Promise.reject(chunkError())) } });

    render(<OpenRegistryModal open={{ id: 'recentlyClosed', args: undefined }} />);
    const dialog = await screen.findByRole('dialog', { name: 'Recently closed' });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Reopen Closed one' }));

    await waitFor(() => expect(loadFailedToasts()).toHaveLength(1));
    expectOneLoadFailedToast();
    expect(logging.logError).toHaveBeenCalledWith('openModal.reopen', expect.any(TypeError));
    await new Promise(resolve => setTimeout(resolve, 0));
    expect(unhandled).toEqual([]);
  });
});
