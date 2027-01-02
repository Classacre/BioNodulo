// A workflow of the desktop app that the person removes from Recently closed
// takes its versions and its audit log along, once the removal can no longer be undone.
import { act, fireEvent, render, screen } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import RecentlyClosedDialog from '../features/workflow/RecentlyClosedDialog';
import type { ClosedTab } from '../features/workflow/closedTabs';
import { rememberClosedTabs } from '../features/workflow/closedTabWrites';
import { LOCAL_WORKFLOWS_KEY } from '../features/workflow/localWorkflowStore';
import { setLanguage } from '../i18n';
import { cloudConfigAtom } from '../state/appAtoms';
import { getDialogSnapshot, resolveDialog } from '../state/dialogs';
import { openWorkflowNamesAtom } from '../state/openTab';
import type { Workflow } from '../types';
import type { BrowserStorageScope } from '../utils/browserStorageScope';

vi.mock('../state/logging', () => ({ logError: vi.fn() }));

const store = getDefaultStore();
let turn = 0;
let scope: BrowserStorageScope;
let forgotten: string[] = [];
let logsForgotten: string[] = [];
const workflow = (id: string): Workflow => ({ id, version: '2.0', app: 'bionodulo', name: id, description: '', nodes: [], edges: [], outputs: {} });
const entry = (key: string, id = key, content = true): ClosedTab => (
  { key, id, name: key, index: 0, viewport: null, closedAt: Date.now(), content, ...(content ? { workflow: workflow(id) } : {}) });

beforeEach(async () => {
  await setLanguage('en');
  localStorage.clear();
  turn += 1;
  scope = { mode: 'local', storageSuffix: `.forget-${turn}`, identity: `forget-${turn}` };
  forgotten = [];
  logsForgotten = [];
  store.set(cloudConfigAtom, { editorMode: false } as never);
  store.set(openWorkflowNamesAtom, {});
  vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit) => {
    const { pathname, searchParams } = new URL(url, 'http://app.test');
    if (init.method === 'DELETE') (pathname.endsWith('/workflow_audit') ? logsForgotten : forgotten).push(searchParams.get('workflow_id')!);
    return new Response(null, { status: 204 });
  }));
});
afterEach(() => { vi.unstubAllGlobals(); });

const show = () => render(<RecentlyClosedDialog scope={scope} onReopen={() => undefined} onClose={() => undefined} />);
const press = (name: string) => act(async () => { fireEvent.click(screen.getByRole('button', { name })); });

it('forgets them when the dialog closes, but not those of a removal that was undone', async () => {
  rememberClosedTabs([entry('one'), entry('two'), entry('three')], scope);
  const dialog = show();
  await press('Remove one');
  await press('Remove two');
  await press('Undo');
  expect(forgotten).toEqual([]);
  dialog.unmount();
  expect(forgotten).toEqual(['one']);
  expect(logsForgotten).toEqual(['one']);
});

it('keeps those of a workflow that is still open, here or in another window, or listed a second time', async () => {
  rememberClosedTabs([entry('here'), entry('elsewhere'), entry('first', 'twice'), entry('second', 'twice'), entry('gone, really?')], scope);
  store.set(openWorkflowNamesAtom, { here: 'Here' });
  localStorage.setItem(LOCAL_WORKFLOWS_KEY, JSON.stringify({ workflows: [workflow('elsewhere')] }));
  const dialog = show();
  for (const name of ['here', 'elsewhere', 'first', 'gone, really?']) await press(`Remove ${name}`);
  dialog.unmount();
  expect(forgotten).toEqual(['gone, really?']);
  expect(logsForgotten).toEqual(['gone, really?']);
});

it('forgets all of them with Remove all, and never those of a cloud workflow', async () => {
  rememberClosedTabs([entry('one'), entry('two'), entry('row', 'row', false)], scope);
  const dialog = show();
  await press('Remove all');
  await act(async () => { resolveDialog(getDialogSnapshot()[0].id, true); });
  dialog.unmount();
  expect(forgotten.sort()).toEqual(['one', 'two']);

  forgotten = [];
  store.set(cloudConfigAtom, { editorMode: true } as never);
  rememberClosedTabs([entry('draft')], scope);
  const hosted = show();
  await press('Remove draft');
  hosted.unmount();
  expect(forgotten).toEqual([]);
});
