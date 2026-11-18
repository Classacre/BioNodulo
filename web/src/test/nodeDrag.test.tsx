import { act, fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import '../i18n';
import { carriesNodeType, NODE_DRAG_TYPE, readNodeDrag, startNodeDrag } from '../features/canvasInput/nodeDrag';
import { createWorkspaceFileDrop } from '../features/canvasInput/workspaceFileDrop';
import { setCanvasPlacementReader } from '../state/canvasViewport';
import type { NodeMetadata, ObjectInfo, Workflow } from '../types';
import type { AppFileActionCopy } from '../utils/appFileActionCopy';

vi.mock('../api/client', () => ({
  apiGet: vi.fn(() => Promise.resolve({ schema_version: 1, total: 0 })),
  apiGetText: vi.fn(),
}));

/** The part of DataTransfer a drag uses, kept in a map as a browser does. */
function dataTransfer(dropEffect: DataTransfer['dropEffect'] = 'none') {
  const data = new Map<string, string>();
  return {
    effectAllowed: 'uninitialized' as DataTransfer['effectAllowed'],
    dropEffect,
    setData: (type: string, value: string) => { data.set(type, value); },
    getData: (type: string) => data.get(type) ?? '',
    get types() { return [...data.keys()]; },
  };
}

const debug: NodeMetadata = { id: 'debug', display_name: 'Debug', category: 'utils', description: 'Print any value' };
const objectInfo: ObjectInfo = { debug };

afterEach(() => {
  localStorage.removeItem('bionodulo.recentNodes');
  setCanvasPlacementReader(null);
});

describe('dragging a node type', () => {
  it('carries the node type under its own data type, to be copied', () => {
    const transfer = dataTransfer();
    startNodeDrag(transfer, 'debug');

    expect(transfer.getData(NODE_DRAG_TYPE)).toBe('debug');
    expect(transfer.effectAllowed).toBe('copy');
    expect(carriesNodeType(transfer)).toBe(true);
    expect(readNodeDrag(transfer)).toBe('debug');
  });

  it('reads nothing from a drag that carries something else', () => {
    const transfer = dataTransfer();
    transfer.setData('application/bionodulo-workspace-file', 'reads.fastq');

    expect(carriesNodeType(transfer)).toBe(false);
    expect(readNodeDrag(transfer)).toBeNull();
  });
});

describe('a Nodes panel row', () => {
  async function renderPanel() {
    Element.prototype.scrollIntoView = vi.fn();
    const { default: NodeLibraryPanel } = await import('../components/panels/NodeLibraryPanel');
    const onAddNode = vi.fn();
    render(<NodeLibraryPanel objectInfo={objectInfo} onAddNode={onAddNode} onAddGeneratedNode={vi.fn()} onClose={vi.fn()} />);
    const search = screen.getByRole('combobox', { name: 'Search nodes' });
    await userEvent.type(search, 'debug');
    return { onAddNode, search, row: screen.getByRole('option', { name: 'Debug' }) };
  }

  it('is draggable, and its drag carries the node type', async () => {
    const { row, onAddNode } = await renderPanel();
    const transfer = dataTransfer();
    fireEvent.dragStart(row, { dataTransfer: transfer });

    expect(row).toHaveAttribute('draggable', 'true');
    expect(readNodeDrag(transfer)).toBe('debug');
    expect(onAddNode).not.toHaveBeenCalled();
  });

  it('counts a drop on the canvas like a click, and a drag let go of elsewhere not at all', async () => {
    const { row } = await renderPanel();
    fireEvent.dragEnd(row, { dataTransfer: dataTransfer('none') });
    expect(localStorage.getItem('bionodulo.recentNodes')).toBeNull();

    fireEvent.dragEnd(row, { dataTransfer: dataTransfer('copy') });
    await act(async () => {});
    expect(JSON.parse(localStorage.getItem('bionodulo.recentNodes') ?? '[]')).toEqual(['debug']);
  });

  it('gives the caret back to the search box after a click adds its node', async () => {
    const { row, search, onAddNode } = await renderPanel();
    await userEvent.click(row);

    expect(onAddNode).toHaveBeenCalledWith(debug);
    expect(search).toHaveFocus();
  });
});

describe('dropping a node type on the canvas', () => {
  function drop(commitHistoryPatch: (patch: Partial<Pick<Workflow, 'nodes' | 'edges'>>) => boolean, transfer = dataTransfer()) {
    const handler = createWorkspaceFileDrop({
      objectInfo,
      canvasRef: { current: { screenToFlow: ({ x, y }) => ({ x: x - 100, y: y - 50 }) } },
      activeWorkflowRef: { current: { nodes: [], edges: [] } },
      commitHistoryPatch,
      appFileActionCopy: { fileTypeFallback: 'file', error: {}, toast: {} } as AppFileActionCopy,
      handleImport: vi.fn(),
    });
    const event = { preventDefault: vi.fn(), clientX: 340, clientY: 270, dataTransfer: transfer };
    return { run: () => handler(event), event };
  }

  it('adds the node with its corner at the drop point', async () => {
    const commit = vi.fn(() => true);
    const transfer = dataTransfer();
    startNodeDrag(transfer, 'debug');
    const { run, event } = drop(commit, transfer);
    await run();

    expect(event.preventDefault).toHaveBeenCalled();
    expect(commit).toHaveBeenCalledTimes(1);
    expect(commit.mock.calls[0][0]).toEqual({ nodes: [expect.objectContaining({ type: 'debug', position: [240, 220] })] });
  });

  it('moves it aside from a node already at the drop point', async () => {
    setCanvasPlacementReader({
      visibleRect: () => ({ x: 0, y: 0, width: 1400, height: 900 }),
      occupiedRects: () => [{ x: 200, y: 200, width: 220, height: 120 }],
      snapGrid: () => null,
    });
    const commit = vi.fn(() => true);
    const transfer = dataTransfer();
    startNodeDrag(transfer, 'debug');
    await drop(commit, transfer).run();

    const [x, y] = commit.mock.calls[0][0].nodes![0].position;
    expect(y).toBe(220);
    expect(x).toBeGreaterThanOrEqual(200 + 220 + 40);
  });

  it('ignores a node type the catalogue does not have', async () => {
    const commit = vi.fn(() => true);
    const transfer = dataTransfer();
    startNodeDrag(transfer, 'gone');
    await drop(commit, transfer).run();

    expect(commit).not.toHaveBeenCalled();
  });
});
