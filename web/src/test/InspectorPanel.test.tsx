import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { getDefaultStore, useAtomValue } from 'jotai';
import { createRef } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { setLanguage } from '../i18n';
import type { WorkflowCanvasRef } from '../components/canvas/canvasModel';
import WorkflowCanvas from '../components/canvas/WorkflowCanvas';
import { RightDock, type RightDockProps } from '../components/layout/EditorShell';
import InspectorPanel, { type InspectorHost } from '../features/inspector/InspectorPanel';
import {
  canvasLevelAtom, inspectorTabAtom, openInspector, publishSelection, selectedNodeIdsAtom,
} from '../features/inspector/inspectorState';
import { rightDockAtom } from '../features/layout/dockLayout';
import { closePanel, closeRightDock, openPanel, openRightDock } from '../features/layout/layoutActions';
import { shellLayoutAtom } from '../features/layout/shellLayout';
import { setSetting } from '../settings/store';
import { editorBoundsAtom } from '../state/layoutAtoms';
import type { NodeMetadata, ObjectInfo, Workflow, WorkflowEdge, WorkflowNode } from '../types';
import { installTestCommands, type TestCommands } from './helpers/commands';

const store = getDefaultStore();

const trim: NodeMetadata = {
  id: 'trim', display_name: 'Trim reads', category: 'trimming', description: 'Cuts adapters and low-quality ends from reads.',
  input_types: {
    required: { reads: { type: 'FASTQ', description: 'Reads to trim' } },
    optional: { quality: { type: 'INT', default: 20, description: 'Lowest base quality kept' } },
  },
  return_types: ['FASTQ'], return_names: ['trimmed'],
};
const objectInfo: ObjectInfo = { trim };

const nodes: WorkflowNode[] = [
  { id: 'a', type: 'trim', position: [0, 0], params: {}, ui: { title: 'Trim first' } },
  { id: 'b', type: 'trim', position: [300, 0], params: { quality: 30 }, ui: { title: 'Trim second' } },
];
const edges: WorkflowEdge[] = [{ id: 'e', from: { node: 'a', output: 'trimmed' }, to: { node: 'b', input: 'reads' } }];

const actions = {
  setTitle: vi.fn(),
  setParam: vi.fn(),
  setShownParam: vi.fn(),
  toggleFlag: vi.fn(),
  remove: vi.fn(),
};
let commands: TestCommands;
let selected: string[] = [];
const host: InspectorHost = { objectInfo, focusNode: vi.fn() };

function show(ids: string[], level: { nodes: WorkflowNode[]; edges: WorkflowEdge[] } = { nodes, edges }) {
  selected = ids;
  act(() => {
    store.set(canvasLevelAtom, level);
    store.set(selectedNodeIdsAtom, ids);
  });
}

/** Lets the frame pass in which the canvas's selection reaches the inspector. */
async function nextFrame() {
  await act(() => new Promise<void>(resolve => { requestAnimationFrame(() => resolve()); }));
}

beforeEach(async () => {
  await setLanguage('en');
  Object.values(actions).forEach(action => action.mockReset());
  vi.mocked(host.focusNode).mockReset();
  selected = [];
  commands = installTestCommands({
    get hasSelection() { return selected.length > 0; },
    canvas: {
      actions,
      getSelectedNodeIds: () => selected,
      getSelectedLinkIds: () => [],
      getSelectedFrameIds: () => [],
    } as unknown as WorkflowCanvasRef,
  });
  store.set(inspectorTabAtom, 'parameters');
});

afterEach(() => {
  commands.dispose();
  act(() => {
    closeRightDock('inspector');
    closeRightDock('ai');
    store.set(canvasLevelAtom, null);
    store.set(selectedNodeIdsAtom, []);
  });
});

describe('the inspector of one node', () => {
  it('shows its title, what it is, and the tabs Parameters, Info and Run, which the arrow keys move between', () => {
    show(['b']);
    render(<InspectorPanel host={host} onClose={vi.fn()} />);
    expect(screen.getByText('Trim second')).toBeInTheDocument();
    expect(screen.getByText('Trim reads')).toBeInTheDocument();
    const tabs = within(screen.getByRole('tablist', { name: 'Inspector tabs' })).getAllByRole('tab');
    expect(tabs.map(tab => tab.textContent)).toEqual(['Parameters', 'Info', 'Run']);
    expect(tabs[0]).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByRole('tabpanel')).toHaveAttribute('aria-labelledby', tabs[0].id);
    expect(screen.getByLabelText('Quality')).toHaveValue('30');

    act(() => tabs[0].focus());
    fireEvent.keyDown(tabs[0], { key: 'ArrowRight' });
    const info = screen.getByRole('tab', { name: 'Info' });
    expect(info).toHaveAttribute('aria-selected', 'true');
    expect(document.activeElement).toBe(info);
    expect(screen.getByRole('tabpanel')).toHaveTextContent('Cuts adapters and low-quality ends from reads.');
    fireEvent.keyDown(info, { key: 'End' });
    expect(screen.getByRole('tab', { name: 'Run' })).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByRole('tabpanel')).toHaveTextContent('This node has not run yet.');
    fireEvent.keyDown(document.activeElement!, { key: 'ArrowRight' });
    expect(screen.getByRole('tab', { name: 'Parameters' })).toHaveAttribute('aria-selected', 'true');
  });

  it('edits through the canvas: a value, Reset and Show on node', () => {
    show(['b']);
    render(<InspectorPanel host={host} onClose={vi.fn()} />);
    const quality = screen.getByLabelText('Quality');
    act(() => quality.focus());
    fireEvent.change(quality, { target: { value: '25' } });
    fireEvent.blur(quality);
    expect(actions.setParam).toHaveBeenCalledExactlyOnceWith('b', 'quality', 25);
    fireEvent.click(screen.getByRole('button', { name: 'Reset Quality to its default' }));
    expect(actions.setParam).toHaveBeenLastCalledWith('b', 'quality', undefined);
    fireEvent.click(screen.getByRole('button', { name: 'Show Quality on the node' }));
    expect(actions.setShownParam).toHaveBeenCalledExactlyOnceWith('b', 'quality', true);
  });

  it('renames the node in its header, only when the name was changed', () => {
    show(['a']);
    render(<InspectorPanel host={host} onClose={vi.fn()} />);
    fireEvent.click(screen.getByRole('button', { name: 'Rename Trim first' }));
    let field = screen.getByRole('textbox', { name: 'Title' });
    expect(document.activeElement).toBe(field);
    fireEvent.keyDown(field, { key: 'Enter' });
    expect(actions.setTitle).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole('button', { name: 'Rename Trim first' }));
    field = screen.getByRole('textbox', { name: 'Title' });
    fireEvent.change(field, { target: { value: 'Reads QC' } });
    fireEvent.keyDown(field, { key: 'Enter' });
    expect(actions.setTitle).toHaveBeenCalledExactlyOnceWith('a', 'Reads QC');
    expect(screen.queryByRole('textbox', { name: 'Title' })).toBeNull();
  });
});

describe('the inspector of several nodes', () => {
  it('says how many are selected and offers Bypass, Mute, Align and Delete for all of them', () => {
    show(['a', 'b']);
    render(<InspectorPanel host={host} onClose={vi.fn()} />);
    expect(screen.getByRole('heading', { name: '2 nodes selected' })).toBeInTheDocument();
    const toolbar = screen.getByRole('toolbar', { name: 'Commands for the selected nodes' });
    expect(within(toolbar).getAllByRole('button').map(button => button.textContent?.trim())).toEqual(['Bypass', 'Mute', 'Align', 'Delete']);
    fireEvent.click(within(toolbar).getByRole('button', { name: /Bypass/ }));
    expect(actions.toggleFlag).toHaveBeenCalledExactlyOnceWith(['a', 'b'], 'bypassed');
    fireEvent.click(within(toolbar).getByRole('button', { name: /Delete/ }));
    expect(actions.remove).toHaveBeenCalledExactlyOnceWith(['a', 'b'], { withSelectedLinks: false });
    fireEvent.click(within(toolbar).getByRole('button', { name: 'Align' }));
    expect(screen.getByRole('menu', { name: 'Align' })).toBeInTheDocument();
  });

  it('offers Delete while one of them can go, and not when every one is pinned', () => {
    const pinned = nodes.map(node => ({ ...node, ui: { ...node.ui, pinned: true } }));
    show(['a', 'b'], { nodes: [pinned[0], nodes[1]], edges });
    const view = render(<InspectorPanel host={host} onClose={vi.fn()} />);
    const toolbar = () => screen.getByRole('toolbar', { name: 'Commands for the selected nodes' });
    expect(within(toolbar()).getByRole('button', { name: /Delete/ })).toBeEnabled();
    show(['a', 'b'], { nodes: pinned, edges });
    view.rerender(<InspectorPanel host={host} onClose={vi.fn()} />);
    expect(within(toolbar()).getByRole('button', { name: /Delete/ })).toBeDisabled();
  });
});

describe('the inspector with nothing selected', () => {
  it('lists the nodes of the workflow; a press selects and frames one', () => {
    show([]);
    render(<InspectorPanel host={host} onClose={vi.fn()} />);
    expect(screen.getByRole('heading', { name: 'Outline' })).toBeInTheDocument();
    expect(screen.getByText('2 nodes · 0 groups')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Trim second/ }));
    expect(host.focusNode).toHaveBeenCalledExactlyOnceWith('b');
  });
});

describe('opening and closing the inspector', () => {
  function Dock({ inspector }: { inspector: InspectorHost }) {
    const { rightDock } = useAtomValue(shellLayoutAtom);
    return (
      <RightDock
        dock={rightDock}
        runs={{} as RightDockProps['runs']}
        comments={{} as RightDockProps['comments']}
        workflow={{ id: 'wf', nodes: [], edges: [] } as unknown as Workflow}
        applyWorkflow={vi.fn()}
        aiDrawerRef={vi.fn()}
        inspector={inspector}
      />
    );
  }

  it('puts the caret in its search box when a command opens it; Escape closes it and gives the keyboard to the selected node', async () => {
    show(['b']);
    render(
      <>
        <div className="react-flow__node selected" data-id="b" tabIndex={0}>Trim second</div>
        <Dock inspector={host} />
      </>,
    );
    act(() => openInspector());
    const search = await screen.findByRole('searchbox', { name: 'Search parameters by name or description' });
    await waitFor(() => expect(document.activeElement).toBe(search));
    fireEvent.keyDown(search, { key: 'Escape' });
    expect(store.get(rightDockAtom)).toBeNull();
    expect(document.activeElement).toHaveAttribute('data-id', 'b');
  });

  it('opens on the tab a menu asked for, for the node it was opened on, once the canvas has selected it', async () => {
    show(['a']);
    render(<Dock inspector={host} />);
    act(() => openInspector('info', 'b'));
    await screen.findByRole('tab', { name: 'Info' });
    expect(screen.getByRole('tab', { name: 'Info' })).toHaveAttribute('aria-selected', 'true');
    // The canvas selects the node it was asked to; the panel follows the selection.
    show(['b']);
    await waitFor(() => expect(document.activeElement).toBe(screen.getByRole('tab', { name: 'Info' })));
    expect(screen.getByText('Trim second')).toBeInTheDocument();
  });

  it('with the setting on, opens when a node is selected and the right side is free, and never replaces the assistant', async () => {
    show([]);
    publishSelection(['a']);
    await nextFrame();
    expect(store.get(rightDockAtom)).toBeNull();

    act(() => setSetting('bionodulo.inspector.openOnSelection', true));
    publishSelection(['b']);
    await nextFrame();
    expect(store.get(rightDockAtom)).toBe('inspector');

    act(() => {
      closeRightDock('inspector');
      openRightDock('ai');
    });
    publishSelection(['a']);
    await nextFrame();
    expect(store.get(rightDockAtom)).toBe('ai');
    act(() => setSetting('bionodulo.inspector.openOnSelection', false));
  });

  it('with the setting on, leaves the right side alone when the panel open on the left would go out of sight', async () => {
    const bounds = store.get(editorBoundsAtom);
    act(() => {
      setSetting('bionodulo.inspector.openOnSelection', true);
      openPanel('nodes');
    });
    try {
      for (const [windowWidth, opens] of [[1024, false], [1120, false], [1130, true], [1440, true]] as const) {
        act(() => {
          closeRightDock('inspector');
          store.set(editorBoundsAtom, { windowWidth, width: windowWidth - 64, height: 600 });
        });
        show([]);
        publishSelection(['a']);
        await nextFrame();
        expect(store.get(rightDockAtom), `${windowWidth} px`).toBe(opens ? 'inspector' : null);
        expect(store.get(shellLayoutAtom).panels.find(panel => panel.id === 'nodes')?.collapsed, `${windowWidth} px`).toBe(false);
      }
      // F4 still opens it there, and the panel on the left waits.
      act(() => store.set(editorBoundsAtom, { windowWidth: 1024, width: 960, height: 600 }));
      act(() => openInspector());
      expect(store.get(rightDockAtom)).toBe('inspector');
    } finally {
      act(() => {
        closePanel('nodes');
        store.set(editorBoundsAtom, bounds);
        setSetting('bionodulo.inspector.openOnSelection', false);
      });
    }
  });

  it('follows the canvas selection at most once a frame', async () => {
    show([]);
    publishSelection(['a']);
    publishSelection(['a', 'b']);
    publishSelection(['b']);
    expect(store.get(selectedNodeIdsAtom)).toEqual([]);
    await nextFrame();
    expect(store.get(selectedNodeIdsAtom)).toEqual(['b']);
  });
});

describe('the canvas and the inspector', () => {
  it('hands the inspector the level on screen, and keeps a parameter on the node as one undo step', async () => {
    const onNodesChange = vi.fn();
    const onPushHistory = vi.fn();
    const ref = createRef<WorkflowCanvasRef>();
    render(<WorkflowCanvas ref={ref} nodes={nodes} edges={edges} objectInfo={objectInfo}
      workflowId="wf" workflowName="Inspector" onNodesChange={onNodesChange} onEdgesChange={vi.fn()}
      onPushHistory={onPushHistory} snapToGrid={false} showMinimap={false} />);
    await screen.findByText('Trim first');
    expect(store.get(canvasLevelAtom)?.nodes.map(node => node.id)).toEqual(['a', 'b']);

    act(() => ref.current?.actions.setShownParam('a', 'quality', true));
    expect(onNodesChange).toHaveBeenLastCalledWith([
      expect.objectContaining({ id: 'a', ui: { title: 'Trim first', shownParams: ['quality'] } }),
      nodes[1],
    ]);
    expect(onPushHistory).toHaveBeenCalledTimes(1);

    const kept = { ...nodes[0], ui: { title: 'Trim first', shownParams: ['quality'] } };
    cleanup();
    const again = createRef<WorkflowCanvasRef>();
    render(<WorkflowCanvas ref={again} nodes={[kept, nodes[1]]} edges={edges} objectInfo={objectInfo}
      workflowId="wf" workflowName="Inspector" onNodesChange={onNodesChange} onEdgesChange={vi.fn()}
      onPushHistory={onPushHistory} snapToGrid={false} showMinimap={false} />);
    await screen.findByText('Trim first');
    act(() => again.current?.actions.setShownParam('a', 'quality', false));
    expect(onNodesChange).toHaveBeenLastCalledWith([expect.objectContaining({ id: 'a', ui: { title: 'Trim first' } }), nodes[1]]);
  });
});
