import { act, render, screen } from '@testing-library/react';
import { Provider, createStore, getDefaultStore } from 'jotai';
import { afterEach, describe, expect, it, vi } from 'vitest';
import '../i18n';
import { ReactFlowProvider, useStoreApi } from '@xyflow/react';
import NodeLogsPopover, { AnchoredNodeLogsPopover, groupLinesByRun } from '../components/canvas/NodeLogsPopover';
import { popoverPosition, type PopoverAnchor } from '../components/canvas/popoverPlacement';
import type { WorkflowCanvasRef } from '../components/canvas/canvasModel';
import { nodeLogsTargetAtom } from '../features/runFeedback/runResults';
import { installTestCommands, type TestCommands } from './helpers/commands';
import { logsAtom } from '../state/logs';
import { canvasRunScopeAtom, runsAtom } from '../state/runs';
import type { LogEntry, RunRecord, Workflow } from '../types';

const entry = (node_id: string, message: string, level: LogEntry['level'] = 'info', run_id = 'r1', timestamp = '2026-08-02T11:22:33.000Z'): LogEntry => ({
  run_id,
  node_id,
  level,
  message,
  timestamp,
});

const anchor: PopoverAnchor = { left: 100, top: 100, right: 300, bottom: 220 };

const run = (run_id: string, workflow_id?: string): RunRecord => ({
  run_id, workflow_id, status: 'completed', workflow_name: run_id, node_statuses: [], node_outputs: {},
  execution_plan: [], previews: {}, artifacts: {},
});
const open = { id: 'wf-open', name: 'Open', version: '2.0', app: 'bionodulo', nodes: [], edges: [] } as unknown as Workflow;

/** The popover over these lines, which are of runs of the open workflow unless `setup` says otherwise. */
function renderWith(logs: LogEntry[], nodeId = 'node-a', setup?: (store: ReturnType<typeof createStore>) => void) {
  const store = createStore();
  store.set(logsAtom, logs);
  store.set(runsAtom, [...new Set(logs.map(line => line.run_id))].map(runId => run(String(runId), 'wf-open')));
  store.set(canvasRunScopeAtom, { workflow: open, editorMode: false, cloudSources: new Map() });
  setup?.(store);
  return render(
    <Provider store={store}>
      <NodeLogsPopover nodeId={nodeId} title="Align reads" anchor={anchor} onClose={vi.fn()} />
    </Provider>
  );
}

describe('NodeLogsPopover', () => {
  it('shows only the lines belonging to that node', () => {
    // The console already shows everything; the point of this panel is the
    // narrowing, so a leaked line from another node defeats it entirely.
    renderWith([
      entry('node-a', 'alpha started'),
      entry('node-b', 'beta started'),
      entry('node-a', 'alpha finished'),
    ]);

    expect(screen.getByText('alpha started')).toBeInTheDocument();
    expect(screen.getByText('alpha finished')).toBeInTheDocument();
    expect(screen.queryByText('beta started')).not.toBeInTheDocument();
  });

  it('says so when a node has produced nothing yet', () => {
    renderWith([entry('node-b', 'unrelated')]);

    expect(screen.getByText(/no logs for this node yet/i)).toBeInTheDocument();
  });

  it('renders the node title rather than the raw id', () => {
    renderWith([entry('node-a', 'alpha')]);

    expect(screen.getByText('Align reads')).toBeInTheDocument();
  });

  it('marks error lines so a failure is visible without reading', () => {
    const { container } = renderWith([entry('node-a', 'it broke', 'error')]);

    expect(container.querySelector('.node-logs-popover-line.is-error')).not.toBeNull();
  });

  it('counts lines in the plural form the number needs', () => {
    const { unmount } = renderWith([entry('node-a', 'only one')]);
    expect(screen.getByText('1 line')).toBeInTheDocument();
    unmount();

    renderWith([entry('node-a', 'one'), entry('node-a', 'two'), entry('node-a', 'three')]);
    expect(screen.getByText('3 lines')).toBeInTheDocument();
  });

  it('shows the newest run first and keeps older runs behind a disclosure', () => {
    // History loaded at startup arrives after live lines, so arrival order is
    // not run order: the newest run is the one with the latest line.
    const { container } = renderWith([
      entry('node-a', 'live run line', 'info', 'run-new', '2026-08-02T12:00:00.000Z'),
      entry('node-a', 'old run line', 'error', 'run-old', '2026-08-01T09:00:00.000Z'),
    ]);

    const newest = container.querySelector('.node-logs-popover-body > .node-logs-popover-line');
    expect(newest?.textContent).toContain('live run line');
    const earlier = container.querySelector('details.node-logs-popover-earlier') as HTMLDetailsElement;
    expect(earlier.open).toBe(false);
    expect(earlier.querySelector('summary')?.textContent).toBe('1 earlier run');
    expect(earlier.textContent).toContain('old run line');
    expect(screen.getByText('1 line')).toBeInTheDocument();
  });

  it('leaves out the runs of another workflow that reuses the node id, and those nobody can place', () => {
    renderWith([
      entry('node-a', 'own run line', 'info', 'run-own', '2026-08-02T11:00:00.000Z'),
      entry('node-a', 'imported copy line', 'info', 'run-copy', '2026-08-02T12:00:00.000Z'),
      entry('node-a', 'unknown run line', 'info', 'run-unknown', '2026-08-02T10:00:00.000Z'),
      entry('node-a', 'program run line', 'info', 'run-program', '2026-08-02T13:00:00.000Z'),
    ], 'node-a', store => {
      store.set(runsAtom, [run('run-program'), run('run-copy', 'wf-copy'), run('run-own', 'wf-open')]);
    });
    expect(screen.getByText('own run line')).toBeInTheDocument();
    expect(screen.queryByText('imported copy line')).not.toBeInTheDocument();
    expect(screen.queryByText('unknown run line')).not.toBeInTheDocument();
    expect(screen.queryByText('program run line')).not.toBeInTheDocument();
  });

  it('shows times as local clock times, not UTC slices', () => {
    const { container } = renderWith([entry('node-a', 'alpha')]);
    const shown = container.querySelector('.node-logs-popover-time')?.textContent;
    expect(shown).toBe(new Intl.DateTimeFormat('en', { hour: 'numeric', minute: '2-digit', second: '2-digit' })
      .format(new Date('2026-08-02T11:22:33.000Z')));
  });

  it('lists every output of the node in its newest run', () => {
    const withOutputs: RunRecord = {
      run_id: 'r1', workflow_id: 'wf', status: 'completed', workflow_name: 'wf', execution_plan: ['node-a'],
      node_statuses: [{ node_id: 'node-a', status: 'completed' }],
      node_outputs: { 'node-a': { result: 'HELLO', length: 5, matched: false, extra: 'x' } },
      previews: {}, artifacts: {},
    };
    renderWith([entry('node-a', 'alpha')], 'node-a', store => {
      store.set(runsAtom, [withOutputs]);
      store.set(canvasRunScopeAtom, { workflow: { id: 'wf', nodes: [] } as unknown as Workflow, editorMode: false, cloudSources: new Map() });
    });
    const outputs = screen.getByLabelText('Outputs');
    expect(outputs.textContent).toContain('HELLO');
    expect(outputs.textContent).toContain('extra');
    expect(outputs.textContent).toContain('false');
  });

  describe('Escape', () => {
    let commands: TestCommands | undefined;
    afterEach(() => {
      commands?.dispose();
      commands = undefined;
      getDefaultStore().set(nodeLogsTargetAtom, null);
    });

    function press(target: EventTarget = document.body, init: KeyboardEventInit = { key: 'Escape', code: 'Escape' }): KeyboardEvent {
      const event = new KeyboardEvent('keydown', { ...init, bubbles: true, cancelable: true });
      act(() => { target.dispatchEvent(event); });
      return event;
    }

    it('closes the open log and nothing else: the subgraph being edited stays open', () => {
      const exitSubgraph = vi.fn();
      commands = installTestCommands({ canvas: { exitSubgraph } as unknown as WorkflowCanvasRef });
      getDefaultStore().set(nodeLogsTargetAtom, 'node-a');
      render(<NodeLogsPopover nodeId="node-a" anchor={anchor} onClose={vi.fn()} />);

      expect(press().defaultPrevented).toBe(true);
      expect(getDefaultStore().get(nodeLogsTargetAtom)).toBeNull();
      expect(exitSubgraph).not.toHaveBeenCalled();
    });

    it('leaves the subgraph when no log is open', () => {
      const exitSubgraph = vi.fn();
      commands = installTestCommands({ canvas: { exitSubgraph } as unknown as WorkflowCanvasRef });
      press();
      expect(exitSubgraph).toHaveBeenCalledOnce();
    });

    it('typed in a field is left to the field', () => {
      commands = installTestCommands({ canvas: { exitSubgraph: vi.fn() } as unknown as WorkflowCanvasRef });
      getDefaultStore().set(nodeLogsTargetAtom, 'node-a');
      render(<><input aria-label="Param" /><NodeLogsPopover nodeId="node-a" anchor={anchor} onClose={vi.fn()} /></>);
      expect(press(screen.getByLabelText('Param')).defaultPrevented).toBe(false);
      expect(getDefaultStore().get(nodeLogsTargetAtom)).toBe('node-a');
    });

    it('leaves the editor shortcuts working while a log is open', () => {
      // The log is not modal: Ctrl+Enter must still run the workflow, and
      // canvas shortcuts such as undo must still reach the canvas.
      commands = installTestCommands({ canvas: { exitSubgraph: vi.fn() } as unknown as WorkflowCanvasRef });
      getDefaultStore().set(nodeLogsTargetAtom, 'node-a');
      render(<NodeLogsPopover nodeId="node-a" anchor={anchor} onClose={vi.fn()} />);

      expect(press(document.body, { key: 'Enter', code: 'Enter', ctrlKey: true }).defaultPrevented).toBe(true);
      expect(commands.services.runWorkflow).toHaveBeenCalledOnce();
      expect(press(document.body, { key: 'z', code: 'KeyZ', ctrlKey: true }).defaultPrevented).toBe(true);
      expect(commands.services.undo).toHaveBeenCalledOnce();
      expect(getDefaultStore().get(nodeLogsTargetAtom)).toBe('node-a');
    });
  });
});

describe('the popover beside a node on the canvas', () => {
  type FlowStore = ReturnType<typeof useStoreApi>;

  function StoreProbe({ onStore }: { onStore: (store: FlowStore) => void }) {
    onStore(useStoreApi());
    return null;
  }

  it('moves when the node grows, without the view or the node moving', () => {
    // A narrow window: no room beside the node, so the popover goes below it.
    vi.spyOn(window, 'innerWidth', 'get').mockReturnValue(500);
    vi.spyOn(window, 'innerHeight', 'get').mockReturnValue(900);
    // The pane starts 100 px from the window's top left; the view is at 100 %.
    const pane = document.createElement('div');
    pane.className = 'react-flow';
    document.body.appendChild(pane);
    pane.getBoundingClientRect = () => new DOMRect(100, 100, 400, 800);

    let flow!: FlowStore;
    // The same position object throughout: the node does not move.
    const internals = { positionAbsolute: { x: 0, y: 0 } };
    const setNode = (height: number) => {
      const node = { id: 'node-a', position: { x: 0, y: 0 }, data: {}, measured: { width: 200, height }, internals };
      act(() => { flow.setState({ domNode: pane, transform: [0, 0, 1], nodeLookup: new Map([['node-a', node]]) as never }); });
    };
    render(
      <ReactFlowProvider>
        <StoreProbe onStore={store => { flow = store; }} />
        <AnchoredNodeLogsPopover nodeId="node-a" onClose={vi.fn()} />
      </ReactFlowProvider>,
    );
    setNode(120);
    const popover = screen.getByRole('dialog', { name: 'Node logs' });
    expect(popover.style.top).toBe('230px');

    // The run finished and its result block made the node taller.
    setNode(200);
    expect(popover.style.top).toBe('310px');
    pane.remove();
    vi.restoreAllMocks();
  });
});

describe('popover placement', () => {
  const viewport = { left: 0, top: 0, right: 1440, bottom: 900 };

  it('opens to the right of the node', () => {
    expect(popoverPosition({ left: 100, top: 200, right: 300, bottom: 320 }, viewport))
      .toEqual({ left: 310, top: 200, width: 460, maxHeight: 320 });
  });

  it('flips to the left when the right side has no room', () => {
    const { left, width } = popoverPosition({ left: 1100, top: 200, right: 1300, bottom: 320 }, viewport);
    expect(left + width).toBeLessThanOrEqual(1100);
  });

  it('stays inside the viewport near the bottom edge and never covers the node when there is room', () => {
    const node = { left: 600, top: 860, right: 800, bottom: 900 };
    const { left, top, width, maxHeight } = popoverPosition(node, viewport);
    expect(top! + maxHeight).toBeLessThanOrEqual(viewport.bottom);
    expect(left >= node.right || left + width <= node.left).toBe(true);
  });

  it('keeps out from under a panel docked over the right of the canvas, below the node when neither side fits', () => {
    const canvas = { left: 56, top: 76, right: 1060, bottom: 900 };
    const node = { left: 450, top: 330, right: 670, bottom: 550 };
    const { left, top, width, maxHeight } = popoverPosition(node, canvas);
    expect(left + width).toBeLessThanOrEqual(canvas.right);
    expect(left).toBeGreaterThanOrEqual(canvas.left);
    expect(top).toBeGreaterThanOrEqual(node.bottom);
    expect(top! + maxHeight).toBeLessThanOrEqual(canvas.bottom);
  });

  it('uses the height that is left under the node in a small window', () => {
    const canvas = { left: 56, top: 76, right: 644, bottom: 700 };
    const node = { left: 243, top: 277, right: 463, bottom: 499 };
    const { top, maxHeight } = popoverPosition(node, canvas);
    expect(top).toBe(509);
    expect(top! + maxHeight).toBeLessThanOrEqual(canvas.bottom);
  });

  it.each([
    ['left', { left: -400, top: 300, right: -180, bottom: 420 }],
    ['right', { left: 1600, top: 300, right: 1820, bottom: 420 }],
    ['top', { left: 600, top: -400, right: 820, bottom: -280 }],
    ['bottom', { left: 600, top: 1000, right: 820, bottom: 1120 }],
  ])('stays inside the area when its node is panned out past the %s edge', (_edge, node) => {
    const canvas = { left: 56, top: 76, right: 1060, bottom: 900 };
    const { left, top, bottom, width, maxHeight } = popoverPosition(node, canvas, 900);
    expect(left).toBeGreaterThanOrEqual(canvas.left);
    expect(left + width).toBeLessThanOrEqual(canvas.right);
    const upper = top ?? 900 - bottom! - maxHeight;
    expect(upper).toBeGreaterThanOrEqual(canvas.top);
    expect(upper + maxHeight).toBeLessThanOrEqual(canvas.bottom);
  });

  it('goes above the node, bottom edge on the node, when there is no room beside or below it', () => {
    const canvas = { left: 0, top: 0, right: 800, bottom: 900 };
    const node = { left: 300, top: 600, right: 520, bottom: 820 };
    const { top, bottom } = popoverPosition(node, canvas, 900);
    expect(top).toBeUndefined();
    expect(900 - bottom!).toBe(590);
  });

  // The comment box beside FastQC at 1024 px: no room on the right, room on
  // the left where another node is, and room under the node.
  it('takes the first place that covers no other node, and the first place when every one does', () => {
    const canvas = { left: 64, top: 76, right: 1024, bottom: 700 };
    const node = { left: 620, top: 143, right: 778, bottom: 326 };
    const size = { width: 260, maxHeight: 340, minWidth: 220, minHeight: 150 };
    const neighbour = { left: 386, top: 140, right: 548, bottom: 330 };
    expect(popoverPosition(node, canvas, 700, size).left).toBe(350);
    const free = popoverPosition(node, canvas, 700, size, [neighbour]);
    expect(free).toMatchObject({ top: 336, width: 260 });
    const box = { left: free.left, top: free.top!, right: free.left + free.width, bottom: free.top! + 150 };
    expect(box.left < neighbour.right && neighbour.left < box.right && box.top < neighbour.bottom).toBe(false);
    const below = { left: 600, top: 340, right: 900, bottom: 520 };
    expect(popoverPosition(node, canvas, 700, size, [neighbour, below]).left).toBe(350);
  });
});

describe('groupLinesByRun', () => {
  it('orders runs by their latest line and keeps each run together', () => {
    const groups = groupLinesByRun([
      entry('n', 'a1', 'info', 'a', '2026-01-01T10:00:00Z'),
      entry('n', 'b1', 'info', 'b', '2026-01-01T11:00:00Z'),
      entry('n', 'a2', 'info', 'a', '2026-01-01T12:00:00Z'),
    ]);
    expect(groups.map(group => [group.runId, group.lines.map(line => line.message)])).toEqual([
      ['a', ['a1', 'a2']],
      ['b', ['b1']],
    ]);
  });
});
