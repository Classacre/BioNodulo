import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { setLanguage } from '../i18n';
import WorkflowOutline, { executionOrder, outlineSections, valuePreview } from '../features/inspector/WorkflowOutline';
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

  it('tells nodes of one title apart by a short preview of their value, and finds them by it', () => {
    const info = {
      ...objectInfo,
      string_primitive: { id: 'string_primitive', display_name: 'String', category: 'utils', input_types: { required: { value: { type: 'STRING' } } } },
      input_file: { id: 'input_file', display_name: 'Input File', category: 'io', input_types: { required: { file: { type: 'FILE' } } } },
    } as unknown as ObjectInfo;
    const strings: WorkflowNode[] = [
      node('s1', { type: 'string_primitive', ui: { title: 'String' }, params: { value: 'egfp	data/egfp_u55762.fasta' } }),
      node('s2', { type: 'string_primitive', ui: { title: 'String' }, params: { value: '{"cai":1.0,"structure":1.0,"gc":1.0,"immune":1.0}' } }),
      node('s3', { type: 'string_primitive', ui: { title: 'String' }, params: { value: '' } }),
      node('f1', { type: 'input_file', ui: { title: 'Input File' }, params: { file: 'data/openvaccine/RYOS_FULL.json' } }),
      node('solo', { ui: { title: 'Report' }, params: { value: 'unseen' } }),
    ];
    render(<WorkflowOutline nodes={strings} edges={[]} objectInfo={info} onFocus={vi.fn()} />);
    const aside = (id: string) => document.querySelector(`[data-node="${id}"] .inspector-outline-kind`)?.textContent ?? null;
    expect(aside('s1')).toBe('egfp data/egfp_u55762.fasta');
    expect(aside('s2')).toBe('{"cai":1.0,"structure":1.0,…');
    // Nothing stored: nothing to show.
    expect(aside('s3')).toBeNull();
    // A title no other row has keeps its kind: none beside a title that is the kind, the kind beside another.
    expect(aside('f1')).toBeNull();
    expect(aside('solo')).toBe('Step');
    expect(screen.getByRole('button', { name: 'String egfp data/egfp_u55762.fasta (Not run yet)' })).toBeInTheDocument();
    fireEvent.change(screen.getByRole('searchbox', { name: 'Filter the nodes' }), { target: { value: 'egfp' } });
    expect(Array.from(document.querySelectorAll<HTMLElement>('[data-node]')).map(row => row.dataset.node)).toEqual(['s1']);
  });

  it('shows a path by its file name', () => {
    const info = { input_file: { id: 'input_file', display_name: 'Input File', category: 'io', input_types: { required: { file: { type: 'FILE' } } } } } as unknown as ObjectInfo;
    expect(valuePreview(node('f', { type: 'input_file', params: { file: 'data/openvaccine/RYOS_FULL.json' } }), info)).toBe('RYOS_FULL.json');
    expect(valuePreview(node('w', { type: 'input_file', params: { file: 'C:\\reads\\a.fq' } }), info)).toBe('a.fq');
    expect(valuePreview(node('n', { type: 'step', params: { count: 13 } }), info)).toBe('13');
  });

  it('shows nothing of a value the secret rule masks, not even its start', () => {
    const info = {
      http: { id: 'http', display_name: 'HTTP Request', category: 'io', input_types: { required: { api_key: { type: 'STRING' }, headers: { type: 'STRING' }, region: { type: 'STRING' } } } },
    } as unknown as ObjectInfo;
    // The first parameter is a secret, the second carries one: the preview is the third.
    const request = node('h', { type: 'http', params: { api_key: 'sk-live-0123456789', headers: 'Authorization: Bearer abc', region: 'eu-west-1' } });
    expect(valuePreview(request, info)).toBe('eu-west-1');
    expect(valuePreview(node('t', { type: 'step', params: { password: 'hunter2' } }), info)).toBe('');
    // A word that only looks like one is shown.
    expect(valuePreview(node('k', { type: 'step', params: { keyword: 'kinase' } }), info)).toBe('kinase');
  });
});
