import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { setLanguage } from '../i18n';
import WorkflowOutline, { executionOrder, outlineSections } from '../features/inspector/WorkflowOutline';
import { workflowParamsHashes } from '../features/runFeedback/runResults';
import { canvasRunScopeAtom, runsAtom } from '../state/runs';
import type { ObjectInfo, RunRecord, Workflow, WorkflowEdge, WorkflowNode } from '../types';

const node = (id: string, extra: Partial<WorkflowNode> = {}): WorkflowNode => ({ id, type: 'step', position: [0, 0], params: {}, ...extra });
const link = (from: string, to: string): WorkflowEdge => ({ id: `${from}-${to}`, from: { node: from, output: 'out' }, to: { node: to, input: 'in' } });
const objectInfo = { step: { id: 'step', display_name: 'Step', category: 'utils' } } as unknown as ObjectInfo;

// Listed out of order on purpose: the outline follows the links.
const nodes: WorkflowNode[] = [
  node('report', { ui: { title: 'Report' } }),
  node('reads', { ui: { title: 'Reads' }, parentId: 'inputs' }),
  node('inputs', { type: 'group', ui: { title: 'Inputs', color: '#0d9488' } }),
  node('trim', { ui: { title: 'Trim' }, parentId: 'qc' }),
  node('qc', { type: 'group', ui: { title: 'Quality control' } }),
  node('check', { ui: { title: 'Check' }, parentId: 'qc' }),
  node('dot', { type: 'reroute' }),
  node('memo', { type: 'note', ui: { title: 'Read me first' }, parentId: 'qc' }),
  node('empty', { type: 'group', ui: { title: 'Later' } }),
];
const edges = [link('reads', 'trim'), link('trim', 'dot'), link('dot', 'check'), link('check', 'report')];

const store = getDefaultStore();

beforeEach(async () => {
  await setLanguage('en');
});
afterEach(() => {
  act(() => store.set(runsAtom, []));
  cleanup();
});

describe('execution order', () => {
  it('puts every node after the nodes that feed it, else keeps the order of the workflow, and a loop last', () => {
    const order = executionOrder([node('c'), node('a'), node('b'), node('x'), node('y')], [
      link('a', 'b'), link('b', 'c'), link('x', 'y'), link('y', 'x'),
    ]);
    expect(order.map(entry => entry.id)).toEqual(['a', 'b', 'c', 'x', 'y']);
  });
});

describe('the outline', () => {
  it('lists the nodes in the order they run under the group they are in; notes and reroutes are left out and an empty group comes last', () => {
    const sections = outlineSections(nodes, edges);
    expect(sections.map(section => [section.heading, section.nodes.map(entry => entry.id)])).toEqual([
      ['Inputs', ['reads']],
      ['Quality control', ['trim', 'check']],
      ['', ['report']],
      ['Later', []],
    ]);
  });

  it('shows the count of nodes and groups, each node with the state of its last run, and a press selects and frames it', () => {
    const onFocus = vi.fn();
    const workflow = { id: 'wf', nodes } as unknown as Workflow;
    const run: RunRecord = {
      run_id: 'r1', workflow_id: 'wf', status: 'error', workflow_name: 'wf', execution_plan: ['reads', 'trim'],
      node_statuses: [{ node_id: 'reads', status: 'completed' }, { node_id: 'trim', status: 'error', error: 'boom' }],
      node_outputs: {}, node_params_hash: workflowParamsHashes(workflow), previews: {}, artifacts: {},
    };
    act(() => {
      store.set(runsAtom, [run]);
      store.set(canvasRunScopeAtom, { workflow, editorMode: false, cloudSources: new Map() });
    });
    render(<WorkflowOutline nodes={nodes} edges={edges} objectInfo={objectInfo} onFocus={onFocus} />);
    expect(screen.getByText('4 nodes · 3 groups')).toBeInTheDocument();
    // The nodes in no group are headed too, so they do not read as part of the group above them.
    expect(screen.getAllByRole('heading', { level: 3 }).map(heading => heading.textContent?.replace(/\d+$/, ''))).toEqual([
      'Inputs', 'Quality control', 'Not in a group', 'Later',
    ]);
    expect(screen.queryByText('Read me first')).not.toBeInTheDocument();
    const trim = screen.getByRole('button', { name: 'Trim (Failed)' });
    expect(trim.querySelector('.inspector-status-dot')).toHaveClass('is-error');
    expect(screen.getByRole('button', { name: 'Reads (Finished)' }).querySelector('.inspector-status-dot')).toHaveClass('is-completed');
    expect(screen.getByRole('button', { name: 'Report (Not run yet)' }).querySelector('.inspector-status-dot')).toHaveClass('is-none');
    fireEvent.click(trim);
    expect(onFocus).toHaveBeenLastCalledWith('trim');
    fireEvent.click(screen.getByRole('button', { name: 'Quality control: 2 nodes' }));
    expect(onFocus).toHaveBeenLastCalledWith('qc');
  });

  it('narrows to the nodes a filter names, or to a group whose title it names', () => {
    render(<WorkflowOutline nodes={nodes} edges={edges} objectInfo={objectInfo} onFocus={vi.fn()} />);
    const filter = screen.getByRole('searchbox', { name: 'Filter the nodes' });
    const rows = () => Array.from(document.querySelectorAll<HTMLElement>('[data-node]')).map(row => row.dataset.node);
    fireEvent.change(filter, { target: { value: 'tri' } });
    expect(rows()).toEqual(['trim']);
    fireEvent.change(filter, { target: { value: 'quality' } });
    expect(rows()).toEqual(['trim', 'check']);
    fireEvent.change(filter, { target: { value: 'nothing' } });
    expect(screen.getByRole('status')).toHaveTextContent('No node matches “nothing”');
  });

  it('lists only what is inside a group when one group is selected', () => {
    render(<WorkflowOutline nodes={nodes} edges={edges} objectInfo={objectInfo} onFocus={vi.fn()} frameId="qc" />);
    expect(Array.from(document.querySelectorAll<HTMLElement>('[data-node]')).map(row => row.dataset.node)).toEqual(['trim', 'check']);
    expect(screen.getByText('2 nodes · 0 groups')).toBeInTheDocument();
  });
});
