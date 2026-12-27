import { fireEvent, render, screen } from '@testing-library/react';
import { Provider, createStore } from 'jotai';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import '../i18n';
import NodeRunResult from '../features/runFeedback/NodeRunResult';
import { nodeLogsTargetAtom, workflowParamsHashes } from '../features/runFeedback/runResults';
import { htmlPreviewStateAtom, lightboxOpenAtom } from '../state/lightboxAtoms';
import { canvasRunScopeAtom, runsAtom } from '../state/runs';
import type { NodeOutputValue, NodeStatus, RunRecord, Workflow } from '../types';

const writeText = vi.fn(() => Promise.resolve());

beforeEach(() => {
  writeText.mockClear();
  Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
});

function setup(node: NodeStatus, outputs?: Record<string, NodeOutputValue>, options: {
  previews?: Record<string, string>;
  editedParams?: Record<string, unknown>;
} = {}) {
  const submitted = { id: 'wf', nodes: [{ id: 'a', type: 'debug', position: [0, 0], params: { v: 1 } }] } as unknown as Workflow;
  const current = options.editedParams
    ? { id: 'wf', nodes: [{ id: 'a', type: 'debug', position: [0, 0], params: options.editedParams }] } as unknown as Workflow
    : submitted;
  const store = createStore();
  const run: RunRecord = {
    run_id: 'r1', workflow_id: 'wf', status: 'completed', workflow_name: 'wf', execution_plan: ['a'],
    node_statuses: [node], node_outputs: outputs ? { a: outputs } : {},
    node_params_hash: workflowParamsHashes(submitted), previews: options.previews ?? {}, artifacts: {},
  };
  store.set(runsAtom, [run]);
  store.set(canvasRunScopeAtom, { workflow: current, editorMode: false, cloudSources: new Map() });
  const view = render(
    <Provider store={store}>
      <NodeRunResult nodeId="a" />
    </Provider>,
  );
  return { store, ...view };
}

describe('NodeRunResult', () => {
  it('shows short outputs as name and value rows, one line each, full value on hover of the value', () => {
    const { container } = setup({ node_id: 'a', status: 'completed' }, { value: 'HELLO BIONODULO\nLINE2X' });
    const row = screen.getByRole('button', { name: 'Copy Value' });
    expect(row.textContent).toContain('Value');
    expect(container.querySelector('.node-run-output-value')?.textContent).toBe('HELLO BIONODULO\nLINE2X');
    expect(container.querySelector('.node-run-output-value')?.getAttribute('title')).toBe('HELLO BIONODULO\nLINE2X');
    fireEvent.click(row);
    expect(writeText).toHaveBeenCalledWith('HELLO BIONODULO\nLINE2X');
    expect(row.textContent).toContain('Copied');
  });

  it('names an output as its port is named and rounds a long number, keeping it whole on hover and in a copy', () => {
    const { container } = setup({ node_id: 'a', status: 'completed' }, { actual_wait_seconds: 5.0088840999960, ratio: 0.000123456789, count: 12 });
    const row = screen.getByRole('button', { name: 'Copy Actual wait seconds' });
    expect(row.querySelector('.node-run-output-name')?.textContent).toBe('Actual wait seconds');
    expect(row.querySelector('.node-run-output-value')?.textContent).toBe('5.009');
    // Under the pointer the name says the name, the value the whole value.
    expect(row.querySelector('.node-run-output-name')?.getAttribute('title')).toBe('Actual wait seconds');
    expect(row.querySelector('.node-run-output-value')?.getAttribute('title')).toBe('5.008884099996');
    expect(row).not.toHaveAttribute('title');
    fireEvent.click(row);
    expect(writeText).toHaveBeenCalledWith('5.008884099996');
    const values = [...container.querySelectorAll('.node-run-output-value')].map(value => value.textContent);
    expect(values.slice(1)).toEqual(['0.0001235', '12']);
  });

  it('shows three rows and a "+N more" that opens the log', () => {
    const { store } = setup({ node_id: 'a', status: 'cached' }, { a: 1, b: 2, c: 3, d: 4, e: 5 });
    expect(screen.getAllByRole('button', { name: /^Copy / })).toHaveLength(3);
    fireEvent.click(screen.getByRole('button', { name: '+2 more' }));
    expect(store.get(nodeLogsTargetAtom)).toBe('a');
  });

  it('opens a file also when the step shows no preview of it, and copies its path from a sign of its own', () => {
    const { store } = setup({ node_id: 'a', status: 'completed' }, { report: '/runs/r1/a/report.html' });
    fireEvent.click(screen.getByRole('button', { name: 'report.html' }));
    expect(writeText).not.toHaveBeenCalled();
    expect(store.get(htmlPreviewStateAtom)).toEqual({
      src: '/api/previews/r1/a?path=%2Fruns%2Fr1%2Fa%2Freport.html', filename: 'report.html', path: '/runs/r1/a/report.html',
    });
    const copy = screen.getByRole('button', { name: 'Copy /runs/r1/a/report.html' });
    fireEvent.click(copy);
    expect(writeText).toHaveBeenCalledWith('/runs/r1/a/report.html');
    expect(copy).toHaveAttribute('title', 'Copied');
  });

  it('opens the preview lightbox from a file chip when the run has a preview', () => {
    const { store } = setup({ node_id: 'a', status: 'completed' }, { plot: '/runs/r1/a/plot.png' }, { previews: { a: '/runs/r1/a/plot.png' } });
    fireEvent.click(screen.getByRole('button', { name: 'plot.png' }));
    expect(store.get(lightboxOpenAtom)).toBe(true);
    expect(store.get(htmlPreviewStateAtom)).toBeNull();
  });

  it('opens from each chip the file it names', () => {
    const { store } = setup(
      { node_id: 'a', status: 'completed' },
      { report: '/runs/r1/a/report.html', table: '/runs/r1/a/data.csv' },
      { previews: { a: '/runs/r1/a/report.html' } },
    );
    const data = screen.getByRole('button', { name: 'data.csv' });
    expect(data.getAttribute('title')).toBe('Open preview of /runs/r1/a/data.csv');
    fireEvent.click(data);
    expect(store.get(htmlPreviewStateAtom)).toMatchObject({ filename: 'data.csv', path: '/runs/r1/a/data.csv' });

    const report = screen.getByRole('button', { name: 'report.html' });
    expect(report.getAttribute('title')).toBe('Open preview of /runs/r1/a/report.html');
    fireEvent.click(report);
    expect(store.get(htmlPreviewStateAtom)).toMatchObject({ filename: 'report.html' });
  });

  it('shows text that only starts with a slash as text, slash and all', () => {
    setup({ node_id: 'a', status: 'completed' }, { value: '/help me' });
    expect(screen.getByRole('button', { name: 'Copy Value' }).textContent).toContain('/help me');
  });

  it('shows the reason of a failed node without the engine prefix, with View log and Copy', () => {
    const { store, container } = setup({ node_id: 'a', status: 'error', error: 'Execution failed for a: Division by zero\nTraceback' });
    expect(container.querySelector('.node-run-error')?.textContent).toBe('Division by zero');
    fireEvent.click(screen.getByRole('button', { name: 'View log' }));
    expect(store.get(nodeLogsTargetAtom)).toBe('a');
    fireEvent.click(screen.getByRole('button', { name: 'Copy' }));
    expect(writeText).toHaveBeenCalledWith('Division by zero\nTraceback');
  });

  it('dims a result once the node was edited after the run', () => {
    const { container } = setup({ node_id: 'a', status: 'completed' }, { value: 'x' }, { editedParams: { v: 2 } });
    const block = container.querySelector('.node-run-result') as HTMLElement;
    expect(block.dataset.stale).toBe('true');
    expect(block.getAttribute('title')).toBe('Made before your last change. Run again to bring it up to date.');
  });

  it('takes no space when there is nothing to show', () => {
    const { container } = setup({ node_id: 'a', status: 'completed' });
    expect(container.firstChild).toBeNull();
    const running = setup({ node_id: 'a', status: 'running' }, { value: 'x' });
    expect(running.container.firstChild).toBeNull();
  });
});
