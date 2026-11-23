import { act, render, screen } from '@testing-library/react';
import { ReactFlowProvider } from '@xyflow/react';
import { Provider, createStore } from 'jotai';
import { afterEach, describe, expect, it, vi } from 'vitest';
import '../i18n';
import NodeRunBadge from '../features/runFeedback/NodeRunBadge';
import { canvasRunScopeAtom, runsAtom } from '../state/runs';
import type { NodeStatus, RunRecord, Workflow } from '../types';

const workflow: Workflow = {
  id: 'wf-1', version: '2.0', app: 'bionodulo', name: 'wf', description: '', nodes: [], edges: [], groups: [],
};

function renderBadge(statuses: NodeStatus[], nodeId = 'a', inactive = false, status: RunRecord['status'] = 'running') {
  const store = createStore();
  const run: RunRecord = {
    run_id: 'r1', workflow_id: 'wf-1', status, workflow_name: 'wf', execution_plan: statuses.map(node => node.node_id),
    node_statuses: statuses, node_outputs: {}, previews: {}, artifacts: {},
  };
  store.set(runsAtom, [run]);
  store.set(canvasRunScopeAtom, { workflow, editorMode: false, cloudSources: new Map() });
  return render(
    <Provider store={store}>
      <ReactFlowProvider>
        <NodeRunBadge nodeId={nodeId} inactive={inactive} />
      </ReactFlowProvider>
    </Provider>,
  );
}

afterEach(() => {
  vi.useRealTimers();
});

describe('NodeRunBadge', () => {
  it('shows a spinner and the elapsed time while the node runs', () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date('2026-11-12T10:00:07.000Z'));
    const { container } = renderBadge([{ node_id: 'a', status: 'running', started_at: '2026-11-12T10:00:00.000Z' }]);
    expect(screen.getByRole('img', { name: 'Running' })).toBeInTheDocument();
    expect(container.querySelector('.node-run-badge-time')?.textContent).toBe('0:07');
    act(() => { vi.advanceTimersByTime(5_000); });
    expect(container.querySelector('.node-run-badge-time')?.textContent).toBe('0:12');
  });

  it('does not read the ticking time aloud', () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date('2026-11-12T10:00:07.000Z'));
    const { container } = renderBadge([{ node_id: 'a', status: 'running', started_at: '2026-11-12T10:00:00.000Z' }]);
    expect(container.querySelector('[role="status"], [aria-live]')).toBeNull();
    expect(container.querySelector('.node-run-badge-time')?.getAttribute('aria-hidden')).toBe('true');
  });

  it('says a node still running in a stopped run is stopping, without a running clock', () => {
    const { container } = renderBadge([{ node_id: 'a', status: 'running', started_at: '2026-11-12T10:00:00.000Z' }], 'a', false, 'cancelled');
    expect(screen.getByRole('img', { name: 'Stopping' })).toBeInTheDocument();
    expect(container.querySelector('.node-run-badge-time')?.textContent).toBe('Stopping');
  });

  it('says a node was stopped by a restart, not cancelled', () => {
    renderBadge([{ node_id: 'a', status: 'skipped', skip_reason: 'interrupted' }]);
    expect(screen.getByText('skipped').getAttribute('title')).toBe('Not finished: the engine restarted during the run');
  });

  it('marks a finished node with a check, not with words', () => {
    renderBadge([{ node_id: 'a', status: 'completed' }]);
    expect(screen.getByRole('img', { name: 'Finished' })).toBeInTheDocument();
  });

  it('tags a cache hit', () => {
    renderBadge([{ node_id: 'a', status: 'cached' }]);
    expect(screen.getByText('cached')).toBeInTheDocument();
  });

  it('marks a failed node', () => {
    const { container } = renderBadge([{ node_id: 'a', status: 'error', error: 'boom' }]);
    expect(screen.getByRole('img', { name: 'Failed' })).toBeInTheDocument();
    expect(container.querySelector('.node-run-badge.is-error')).not.toBeNull();
  });

  it('tags a skipped node and says which node stopped it', () => {
    renderBadge([
      { node_id: 'math', status: 'error', error: 'Division by zero' },
      { node_id: 'a', status: 'skipped', skip_reason: 'upstream-failed' },
    ]);
    const tag = screen.getByText('skipped');
    // The canvas resolves titles; outside one the node id stands in.
    expect(tag.getAttribute('title')).toBe('Not run because math failed');
  });

  it('shows nothing for a node that never ran', () => {
    const { container } = renderBadge([{ node_id: 'other', status: 'completed' }]);
    expect(container.querySelector('.node-run-badge')).toBeNull();
  });

  it('shows nothing for a pending node', () => {
    const { container } = renderBadge([{ node_id: 'a', status: 'pending' }]);
    expect(container.querySelector('.node-run-badge')).toBeNull();
  });

  it('shows nothing for a muted or bypassed node', () => {
    const { container } = renderBadge([{ node_id: 'a', status: 'skipped', skip_reason: 'muted' }], 'a', true);
    expect(container.querySelector('.node-run-badge')).toBeNull();
  });
});
