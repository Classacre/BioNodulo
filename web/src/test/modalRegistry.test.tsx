import { act, fireEvent, render, renderHook, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ModalHost } from '../features/modals/ModalHost';
import { getDefaultStore } from 'jotai';
import { activeModalAtom, closeModal, openModal } from '../features/modals/modalRegistry';
import { useRestoreVersion } from '../features/modals/useRestoreVersion';
import { foreignContent } from '../features/runs/foreignContent';
import { collabRoom, type CollabRoomSync } from '../state/collabSession';
import { dismissAllNotifications, getNotificationsSnapshot } from '../state/notifications';
import { openWorkflowAtom } from '../state/openTab';
import type { Workflow } from '../types';
import '../i18n';
import { installTestCommands, type TestCommands } from './helpers/commands';

// Stand-ins for the modal modules: each records when its code is loaded.
const loaded = vi.hoisted(() => ({ export: vi.fn(), import: vi.fn(), bulk: vi.fn() }));

vi.mock('../components/modals/ExportModal', async () => {
  loaded.export();
  const { createElement } = await import('react');
  return {
    default: ({ workflow, onClose }: { workflow: Workflow; onClose: () => void }) => createElement('div', { role: 'dialog', 'aria-label': 'Export stub' },
      createElement('span', null, workflow.name),
      createElement('button', { type: 'button', onClick: onClose }, 'Close export')),
  };
});
vi.mock('../components/modals/ImportModal', async () => {
  loaded.import();
  const { createElement } = await import('react');
  return {
    default: ({ onImport, draft }: { onImport: (workflow: Workflow) => void; draft?: { format: string; source: string } }) => createElement('div', { role: 'dialog', 'aria-label': 'Import stub' },
      createElement('span', null, draft ? `${draft.format}: ${draft.source}` : 'empty'),
      createElement('button', { type: 'button', onClick: () => onImport({ ...workflow, id: 'imported', name: 'Imported' }) }, 'Import it')),
  };
});
vi.mock('../components/modals/BulkParamModal', async () => {
  loaded.bulk();
  const { createElement } = await import('react');
  return {
    default: ({ nodes, onApply }: { nodes: Workflow['nodes']; onApply: (changes: Array<{ key: string; values: Map<string, unknown> }>) => void }) => createElement('div', { role: 'dialog', 'aria-label': 'Bulk stub' },
      createElement('span', null, nodes.map(node => node.id).join(',')),
      createElement('button', { type: 'button', onClick: () => onApply([
        { key: 'threads', values: new Map(nodes.map(node => [node.id, 8])) },
        { key: 'seed', values: new Map([['c', 1], ['b', 1]]) },
      ]) }, 'Apply')),
  };
});

const workflow: Workflow = {
  id: 'wf', version: '1', app: 'bionodulo', name: 'Alignment', description: '',
  nodes: [
    { id: 'a', type: 'bwa', position: [0, 0], params: { threads: 2 } },
    { id: 'b', type: 'bwa', position: [0, 0], params: { threads: 2 } },
    { id: 'c', type: 'bwa', position: [0, 0], params: { threads: 2 } },
  ],
  edges: [],
};

/** The modal ModalHost shows, as it reads it. */
const activeModalId = () => getDefaultStore().get(activeModalAtom)?.id;

describe('modal registry', () => {
  // The shell's services, and the open workflow as the shell publishes it.
  let commands: TestCommands;
  beforeEach(() => {
    commands = installTestCommands();
    getDefaultStore().set(openWorkflowAtom, workflow);
  });
  afterEach(() => {
    act(() => { for (const id of ['export', 'import', 'bulkParams'] as const) closeModal(id); });
    act(() => dismissAllNotifications());
    commands.dispose();
    getDefaultStore().set(openWorkflowAtom, null);
  });

  it('mounts nothing and loads no modal code while nothing is open', () => {
    render(<ModalHost />);
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(loaded.export).not.toHaveBeenCalled();
    expect(loaded.import).not.toHaveBeenCalled();
  });

  it('loads a modal the first time it opens, mounts it while open and unmounts it on close', async () => {
    render(<ModalHost />);
    act(() => openModal('export'));
    expect(await screen.findByRole('dialog', { name: 'Export stub' })).toHaveTextContent('Alignment');
    expect(loaded.export).toHaveBeenCalledTimes(1);
    expect(activeModalId()).toBe('export');

    fireEvent.click(screen.getByRole('button', { name: 'Close export' }));
    expect(screen.queryByRole('dialog', { name: 'Export stub' })).not.toBeInTheDocument();
    expect(activeModalId()).toBeUndefined();
  });

  it('replaces one exclusive modal with the next', async () => {
    render(<ModalHost />);
    act(() => openModal('export'));
    await screen.findByRole('dialog', { name: 'Export stub' });

    act(() => openModal('import'));
    expect(await screen.findByRole('dialog', { name: 'Import stub' })).toBeInTheDocument();
    expect(screen.queryByRole('dialog', { name: 'Export stub' })).not.toBeInTheDocument();
    expect(activeModalId()).not.toBe('export');
    expect(activeModalId()).toBe('import');
  });

  it('edits the nodes that were selected when the bulk dialog opened, in one update', async () => {
    const { replaceOpenWorkflow: updateWorkflow, editNodes } = commands.services;
    render(<ModalHost />);
    act(() => openModal('bulkParams', { nodeIds: ['a', 'c'] }));
    expect(await screen.findByRole('dialog', { name: 'Bulk stub' })).toHaveTextContent('a,c');

    fireEvent.click(screen.getByRole('button', { name: 'Apply' }));

    // An edit of the nodes, not a replacement of the workflow.
    expect(updateWorkflow).not.toHaveBeenCalled();
    expect(editNodes).toHaveBeenCalledTimes(1);
    const nodes = editNodes.mock.calls[0][0] as Workflow['nodes'];
    expect(nodes.map(node => node.params.threads)).toEqual([8, 2, 8]);
    // Only the nodes a change has a value for, and none that was not selected.
    expect(nodes.map(node => 'seed' in node.params)).toEqual([false, false, true]);
    expect(getNotificationsSnapshot()[0]?.tone).toBe('success');
  });
});

describe('what a modal shows and does', () => {
  let commands: TestCommands;
  beforeEach(() => {
    commands = installTestCommands();
    getDefaultStore().set(openWorkflowAtom, workflow);
  });
  afterEach(() => {
    act(() => { for (const id of ['export', 'import'] as const) closeModal(id); });
    commands.dispose();
    getDefaultStore().set(openWorkflowAtom, null);
  });

  it('shows the open workflow the shell published, also when it changes while the modal is open', async () => {
    render(<ModalHost />);
    act(() => openModal('export'));
    expect(await screen.findByRole('dialog', { name: 'Export stub' })).toHaveTextContent('Alignment');
    act(() => getDefaultStore().set(openWorkflowAtom, { ...workflow, name: 'Renamed' }));
    expect(screen.getByRole('dialog', { name: 'Export stub' })).toHaveTextContent('Renamed');
  });

  it('opens the Import dialog empty, or with what a dropped file put into it', async () => {
    render(<ModalHost />);
    act(() => openModal('import'));
    expect(await screen.findByRole('dialog', { name: 'Import stub' })).toHaveTextContent('empty');
    act(() => closeModal('import'));
    act(() => openModal('import', { format: 'cwl', source: 'class: Workflow' }));
    expect(await screen.findByRole('dialog', { name: 'Import stub' })).toHaveTextContent('cwl: class: Workflow');
  });

  it('acts on the editor through the services the shell offers when it acts', async () => {
    render(<ModalHost />);
    act(() => openModal('import'));
    const importIt = await screen.findByRole('button', { name: 'Import it' });
    // The shell published newer services after the modal opened: the modal uses those.
    const importWorkflow = vi.fn();
    act(() => commands.setContext({ services: { ...commands.services, importWorkflow } } as never));
    fireEvent.click(importIt);
    expect(commands.services.importWorkflow).not.toHaveBeenCalled();
    expect(importWorkflow).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ id: 'imported', name: 'Imported' }));
  });

  it('draws nothing before the shell has published an open workflow', () => {
    getDefaultStore().set(openWorkflowAtom, null);
    render(<ModalHost />);
    act(() => openModal('export'));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });
});

describe('useRestoreVersion', () => {
  afterEach(() => { collabRoom.current = null; });

  it('replaces the graph and hands the result to the open room', () => {
    const replaceWorkflow = vi.fn();
    collabRoom.current = { replaceWorkflow, canWrite: () => true } as unknown as CollabRoomSync;
    const updateWorkflow = vi.fn();
    const { result } = renderHook(() => useRestoreVersion(workflow, updateWorkflow));

    result.current({ nodes: { a: workflow.nodes[0] }, edges: [], groups: {} });
    result.current(null);

    expect(updateWorkflow).toHaveBeenCalledTimes(1);
    const restored = updateWorkflow.mock.calls[0][0] as Workflow;
    expect(restored.id).toBe('wf');
    expect(restored.nodes.map(node => node.id)).toEqual(['a']);
    expect(replaceWorkflow).toHaveBeenCalledWith(restored);
  });

  it('refuses a viewer, who may not change the room, and says why', () => {
    dismissAllNotifications();
    const replaceWorkflow = vi.fn();
    collabRoom.current = { replaceWorkflow, canWrite: () => false } as unknown as CollabRoomSync;
    const updateWorkflow = vi.fn();
    const { result } = renderHook(() => useRestoreVersion(workflow, updateWorkflow));
    result.current({ nodes: { a: workflow.nodes[0] }, edges: [] });
    expect(updateWorkflow).not.toHaveBeenCalled();
    expect(replaceWorkflow).not.toHaveBeenCalled();
    expect(getNotificationsSnapshot().map(item => item.title)).toEqual([
      'You joined as a viewer: only an editor can restore a version.',
    ]);
    dismissAllNotifications();
  });

  it('restores the groups of a version an older editor saved as frames', () => {
    const updateWorkflow = vi.fn();
    const { result } = renderHook(() => useRestoreVersion(workflow, updateWorkflow));
    result.current({
      nodes: { a: { ...workflow.nodes[0], position: [20, 60] } }, edges: [],
      groups: { g: { id: 'g', name: 'Older frame', position: [0, 0], width: 400, height: 300, color: '#22c55e', collapsed: false } },
    });
    const restored = updateWorkflow.mock.calls[0][0] as Workflow;
    expect('groups' in restored).toBe(false);
    expect(restored.nodes.map(node => [node.id, node.type, node.parentId])).toEqual([['g', 'group', undefined], ['a', workflow.nodes[0].type, 'g']]);
    expect(restored.nodes[0].ui).toMatchObject({ title: 'Older frame', color: '#22c55e' });
  });

  it('restores into the tab alone when no room is open', () => {
    const updateWorkflow = vi.fn();
    const { result } = renderHook(() => useRestoreVersion(workflow, updateWorkflow));
    result.current({ nodes: {}, edges: [], groups: {} });
    expect(updateWorkflow.mock.calls[0][0].nodes).toEqual([]);
  });

  it('leaves out links the editor cannot use, inside subgraphs too, and says how many', async () => {
    dismissAllNotifications();
    const replaceWorkflow = vi.fn();
    collabRoom.current = { replaceWorkflow, canWrite: () => true } as unknown as CollabRoomSync;
    const updateWorkflow = vi.fn();
    const { result } = renderHook(() => useRestoreVersion(workflow, updateWorkflow));
    const good = { id: 'g', from: { node: 'x', output: 'o' }, to: { node: 'x', input: 'i' } };
    const inner = { nodes: [{ id: 'x', type: 'debug' }], edges: [good, { id: 'half', from: { node: 'x', output: 'o' } }] };
    result.current({ nodes: { s: { id: 's', type: 'subgraph', position: [0, 0], params: { workflow: inner } } }, edges: ['junk'] });

    const restored = updateWorkflow.mock.calls[0][0] as Workflow;
    expect(restored.edges).toEqual([]);
    expect((restored.nodes[0].params.workflow as Workflow).edges).toEqual([good]);
    expect(replaceWorkflow).toHaveBeenCalledWith(restored);
    await waitFor(() => expect(getNotificationsSnapshot()).toEqual([expect.objectContaining({ id: 'dropped-links:wf', tone: 'warning' })]));
    dismissAllNotifications();
  });

  it('leaves a restored version that differs to a press of Run, not to a queue mode', () => {
    foreignContent.clear('wf');
    const { result } = renderHook(() => useRestoreVersion(workflow, vi.fn()));
    result.current({ nodes: Object.fromEntries(workflow.nodes.map(node => [node.id, node])), edges: workflow.edges, groups: {} });
    expect(foreignContent.has('wf')).toBe(false);
    result.current({ nodes: { a: workflow.nodes[0] }, edges: [], groups: {} });
    expect(foreignContent.has('wf')).toBe(true);
    foreignContent.clear('wf');
  });
});
