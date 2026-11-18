import { act, cleanup, fireEvent, render, renderHook, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ModalHost, type ModalShell } from '../features/modals/ModalHost';
import { closeModal, isModalOpen, openModal, setModalOpen } from '../features/modals/modalRegistry';
import { useRestoreVersion } from '../features/modals/useRestoreVersion';
import { dismissAllNotifications, getNotificationsSnapshot } from '../state/notifications';
import type { Workflow } from '../types';
import '../i18n';

// Stand-ins for the modal modules: each records when its code is loaded.
const loaded = vi.hoisted(() => ({ export: vi.fn(), import: vi.fn(), ai: vi.fn(), bulk: vi.fn() }));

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
vi.mock('../components/modals/AIWorkflowModal', async () => {
  loaded.ai();
  const { createElement } = await import('react');
  return { default: () => createElement('aside', { 'aria-label': 'AI stub' }) };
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
    consoleExclusive: false,
    updateWorkflow: vi.fn(),
    importWorkflow: vi.fn(),
    applyWorkflow: vi.fn(),
    submitBatch: vi.fn(),
    focusNode: vi.fn(),
    openRecent: vi.fn(),
    dismissGettingStarted: vi.fn(),
    openCloudWorkflow: vi.fn(),
    newCloudWorkflow: vi.fn(),
    ...overrides,
  };
}

afterEach(() => {
  act(() => { for (const id of ['export', 'import', 'bulkParams', 'ai'] as const) closeModal(id); });
  act(() => dismissAllNotifications());
  cleanup();
});

describe('modal registry', () => {
  it('mounts nothing and loads no modal code while nothing is open', () => {
    render(<ModalHost shell={shell()} />);
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(loaded.export).not.toHaveBeenCalled();
    expect(loaded.import).not.toHaveBeenCalled();
    expect(loaded.ai).not.toHaveBeenCalled();
  });

  it('loads a modal the first time it opens, mounts it while open and unmounts it on close', async () => {
    render(<ModalHost shell={shell()} />);
    act(() => openModal('export'));
    expect(await screen.findByRole('dialog', { name: 'Export stub' })).toHaveTextContent('Alignment');
    expect(loaded.export).toHaveBeenCalledTimes(1);
    expect(isModalOpen('export')).toBe(true);

    fireEvent.click(screen.getByRole('button', { name: 'Close export' }));
    expect(screen.queryByRole('dialog', { name: 'Export stub' })).not.toBeInTheDocument();
    expect(isModalOpen('export')).toBe(false);
  });

  it('replaces one exclusive modal with the next', async () => {
    render(<ModalHost shell={shell()} />);
    act(() => openModal('export'));
    await screen.findByRole('dialog', { name: 'Export stub' });

    act(() => openModal('import'));
    expect(await screen.findByRole('dialog', { name: 'Import stub' })).toBeInTheDocument();
    expect(screen.queryByRole('dialog', { name: 'Export stub' })).not.toBeInTheDocument();
    expect(isModalOpen('export')).toBe(false);
    expect(isModalOpen('import')).toBe(true);
  });

  it('keeps the AI drawer open beside an exclusive modal', async () => {
    render(<ModalHost shell={shell()} />);
    act(() => setModalOpen('ai', wasOpen => !wasOpen));
    expect(await screen.findByLabelText('AI stub')).toBeInTheDocument();

    act(() => openModal('export'));
    await screen.findByRole('dialog', { name: 'Export stub' });
    expect(screen.getByLabelText('AI stub')).toBeInTheDocument();

    act(() => closeModal('export'));
    expect(screen.getByLabelText('AI stub')).toBeInTheDocument();
    act(() => setModalOpen('ai', wasOpen => !wasOpen));
    expect(screen.queryByLabelText('AI stub')).not.toBeInTheDocument();
  });

  it('edits the nodes that were selected when the bulk dialog opened, in one update', async () => {
    const updateWorkflow = vi.fn();
    render(<ModalHost shell={shell({ updateWorkflow })} />);
    act(() => openModal('bulkParams', { nodeIds: ['a', 'c'] }));
    expect(await screen.findByRole('dialog', { name: 'Bulk stub' })).toHaveTextContent('a,c');

    fireEvent.click(screen.getByRole('button', { name: 'Apply' }));

    expect(updateWorkflow).toHaveBeenCalledTimes(1);
    const next = updateWorkflow.mock.calls[0][0] as Workflow;
    expect(next.nodes.map(node => node.params.threads)).toEqual([8, 2, 8]);
    expect(next.nodes.every(node => !('absent' in node.params))).toBe(true);
    expect(getNotificationsSnapshot()[0]?.tone).toBe('success');
  });
});

describe('useRestoreVersion', () => {
  it('replaces the graph, sends it through the bridge and publishes the snapshot', () => {
    const bridge = { onNodesChanged: vi.fn(), onEdgesChanged: vi.fn(), onGroupsChanged: vi.fn() };
    const updateWorkflow = vi.fn();
    const publishSnapshot = vi.fn(async () => undefined);
    const { result } = renderHook(() => useRestoreVersion({
      workflowRef: { current: { ...workflow, id: 'stale' } },
      workflowId: 'wf',
      bridgeRef: { current: bridge as never },
      updateWorkflow,
      publishSnapshot,
    }));

    result.current({ nodes: { a: workflow.nodes[0] }, edges: [], groups: {} });
    result.current(null);

    expect(updateWorkflow).toHaveBeenCalledTimes(1);
    const restored = updateWorkflow.mock.calls[0][0] as Workflow;
    expect(restored.id).toBe('wf');
    expect(restored.nodes.map(node => node.id)).toEqual(['a']);
    expect(bridge.onNodesChanged).toHaveBeenCalledWith(restored.nodes);
    expect(publishSnapshot).toHaveBeenCalledWith(restored);
  });
});
