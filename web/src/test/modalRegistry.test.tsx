import { act, cleanup, fireEvent, render, renderHook, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ModalHost, type ModalShell } from '../features/modals/ModalHost';
import { getDefaultStore } from 'jotai';
import { activeModalAtom, closeModal, openModal } from '../features/modals/modalRegistry';
import { useRestoreVersion } from '../features/modals/useRestoreVersion';
import { foreignContent } from '../features/runs/foreignContent';
import { collabRoom, type CollabRoomSync } from '../state/collabSession';
import { dismissAllNotifications, getNotificationsSnapshot } from '../state/notifications';
import type { Workflow } from '../types';
import '../i18n';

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
  return { default: () => createElement('div', { role: 'dialog', 'aria-label': 'Import stub' }) };
});
vi.mock('../components/modals/BulkParamModal', async () => {
  loaded.bulk();
  const { createElement } = await import('react');
  return {
    default: ({ nodes, onApply }: { nodes: Workflow['nodes']; onApply: (changes: Array<{ key: string; value: unknown }>) => void }) => createElement('div', { role: 'dialog', 'aria-label': 'Bulk stub' },
      createElement('span', null, nodes.map(node => node.id).join(',')),
      createElement('button', { type: 'button', onClick: () => onApply([{ key: 'threads', value: 8 }, { key: 'absent', value: 1 }]) }, 'Apply')),
  };
});

const workflow: Workflow = {
  id: 'wf', version: '1', app: 'bionodulo', name: 'Alignment', description: '',
  nodes: [
    { id: 'a', type: 'bwa', position: [0, 0], params: { threads: 2 } },
    { id: 'b', type: 'bwa', position: [0, 0], params: { threads: 2 } },
    { id: 'c', type: 'bwa', position: [0, 0], params: { threads: 2 } },
  ],
  edges: [], groups: [],
};

function shell(overrides: Partial<ModalShell> = {}): ModalShell {
  return {
    workflow,
    objectInfo: {},
    updateWorkflow: vi.fn(),
    editNodes: vi.fn(),
    importWorkflow: vi.fn(),
    applyWorkflow: vi.fn(),
    submitBatch: vi.fn(),
    focusNode: vi.fn(),
    openRecent: vi.fn(),
    openCloudWorkflow: vi.fn(),
    newCloudWorkflow: vi.fn(),
    ...overrides,
  };
}

/** The modal ModalHost shows, as it reads it. */
const activeModalId = () => getDefaultStore().get(activeModalAtom)?.id;

afterEach(() => {
  act(() => { for (const id of ['export', 'import', 'bulkParams'] as const) closeModal(id); });
  act(() => dismissAllNotifications());
  cleanup();
});

describe('modal registry', () => {
  it('mounts nothing and loads no modal code while nothing is open', () => {
    render(<ModalHost shell={shell()} />);
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(loaded.export).not.toHaveBeenCalled();
    expect(loaded.import).not.toHaveBeenCalled();
  });

  it('loads a modal the first time it opens, mounts it while open and unmounts it on close', async () => {
    render(<ModalHost shell={shell()} />);
    act(() => openModal('export'));
    expect(await screen.findByRole('dialog', { name: 'Export stub' })).toHaveTextContent('Alignment');
    expect(loaded.export).toHaveBeenCalledTimes(1);
    expect(activeModalId()).toBe('export');

    fireEvent.click(screen.getByRole('button', { name: 'Close export' }));
    expect(screen.queryByRole('dialog', { name: 'Export stub' })).not.toBeInTheDocument();
    expect(activeModalId()).toBeUndefined();
  });

  it('replaces one exclusive modal with the next', async () => {
    render(<ModalHost shell={shell()} />);
    act(() => openModal('export'));
    await screen.findByRole('dialog', { name: 'Export stub' });

    act(() => openModal('import'));
    expect(await screen.findByRole('dialog', { name: 'Import stub' })).toBeInTheDocument();
    expect(screen.queryByRole('dialog', { name: 'Export stub' })).not.toBeInTheDocument();
    expect(activeModalId()).not.toBe('export');
    expect(activeModalId()).toBe('import');
  });

  it('edits the nodes that were selected when the bulk dialog opened, in one update', async () => {
    const updateWorkflow = vi.fn();
    const editNodes = vi.fn();
    render(<ModalHost shell={shell({ updateWorkflow, editNodes })} />);
    act(() => openModal('bulkParams', { nodeIds: ['a', 'c'] }));
    expect(await screen.findByRole('dialog', { name: 'Bulk stub' })).toHaveTextContent('a,c');

    fireEvent.click(screen.getByRole('button', { name: 'Apply' }));

    // An edit of the nodes, not a replacement of the workflow.
    expect(updateWorkflow).not.toHaveBeenCalled();
    expect(editNodes).toHaveBeenCalledTimes(1);
    const nodes = editNodes.mock.calls[0][0] as Workflow['nodes'];
    expect(nodes.map(node => node.params.threads)).toEqual([8, 2, 8]);
    expect(nodes.every(node => !('absent' in node.params))).toBe(true);
    expect(getNotificationsSnapshot()[0]?.tone).toBe('success');
  });
});

describe('useRestoreVersion', () => {
  afterEach(() => { collabRoom.current = null; });

  it('replaces the graph and hands the result to the open room', () => {
    const replaceWorkflow = vi.fn();
    collabRoom.current = { replaceWorkflow } as unknown as CollabRoomSync;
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

  it('restores into the tab alone when no room is open', () => {
    const updateWorkflow = vi.fn();
    const { result } = renderHook(() => useRestoreVersion(workflow, updateWorkflow));
    result.current({ nodes: {}, edges: [], groups: {} });
    expect(updateWorkflow.mock.calls[0][0].nodes).toEqual([]);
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
