import { render, screen } from '@testing-library/react';
import { Provider, createStore } from 'jotai';
import { describe, expect, it, vi } from 'vitest';
import '../i18n';
import NodeLogsPopover, { groupLinesByRun, popoverPosition, type PopoverAnchor } from '../components/canvas/NodeLogsPopover';
import { logsAtom } from '../state/logs';
import { canvasRunScopeAtom, runsAtom } from '../state/runs';
import type { LogEntry, RunRecord } from '../types';

const entry = (node_id: string, message: string, level: LogEntry['level'] = 'info', run_id = 'r1', timestamp = '2026-08-02T11:22:33.000Z'): LogEntry => ({
  run_id,
  node_id,
  level,
  message,
  timestamp,
});

const anchor: PopoverAnchor = { left: 100, top: 100, right: 300, bottom: 220 };

function renderWith(logs: LogEntry[], nodeId = 'node-a', setup?: (store: ReturnType<typeof createStore>) => void) {
  const store = createStore();
  store.set(logsAtom, logs);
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

  it('shows times as local clock times, not UTC slices', () => {
    const { container } = renderWith([entry('node-a', 'alpha')]);
    const shown = container.querySelector('.node-logs-popover-time')?.textContent;
    expect(shown).toBe(new Intl.DateTimeFormat('en', { hour: 'numeric', minute: '2-digit', second: '2-digit' })
      .format(new Date('2026-08-02T11:22:33.000Z')));
  });

  it('lists every output of the node in its newest run', () => {
    const run: RunRecord = {
      run_id: 'r1', status: 'completed', workflow_name: 'wf', execution_plan: ['node-a'],
      node_statuses: [{ node_id: 'node-a', status: 'completed' }],
      node_outputs: { 'node-a': { result: 'HELLO', length: 5, matched: false, extra: 'x' } },
      previews: {}, artifacts: {},
    };
    renderWith([entry('node-a', 'alpha')], 'node-a', store => {
      store.set(runsAtom, [run]);
      store.set(canvasRunScopeAtom, { workflow: null, editorMode: false, cloudSources: new Map() });
    });
    const outputs = screen.getByLabelText('Outputs');
    expect(outputs.textContent).toContain('HELLO');
    expect(outputs.textContent).toContain('extra');
    expect(outputs.textContent).toContain('false');
  });

  it('closes on Escape', () => {
    const onClose = vi.fn();
    const store = createStore();
    store.set(logsAtom, [entry('node-a', 'alpha')]);
    render(
      <Provider store={store}>
        <NodeLogsPopover nodeId="node-a" anchor={anchor} onClose={onClose} />
      </Provider>
    );

    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));

    expect(onClose).toHaveBeenCalled();
  });
});

describe('popover placement', () => {
  const viewport = { width: 1440, height: 900 };

  it('opens to the right of the node', () => {
    expect(popoverPosition({ left: 100, top: 200, right: 300, bottom: 320 }, viewport)).toEqual({ left: 310, top: 200 });
  });

  it('flips to the left when the right side has no room', () => {
    const { left } = popoverPosition({ left: 1100, top: 200, right: 1300, bottom: 320 }, viewport);
    expect(left + 460).toBeLessThanOrEqual(1100);
  });

  it('stays inside the viewport near the bottom edge and never covers the node when there is room', () => {
    const node = { left: 600, top: 860, right: 800, bottom: 900 };
    const { left, top } = popoverPosition(node, viewport);
    expect(top + 320).toBeLessThanOrEqual(viewport.height);
    expect(left >= node.right || left + 460 <= node.left).toBe(true);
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
