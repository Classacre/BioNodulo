import { createStore } from 'jotai';
import { describe, expect, it } from 'vitest';
import {
  classifyOutput,
  failureReason,
  fileName,
  firstLine,
  nodeParamsHash,
  nodeResultAtomFamily,
  previewForOutput,
  samePath,
  staleNodes,
  workflowLinksHashes,
  workflowParamsHashes,
} from '../features/runFeedback/runResults';
import { capNodeOutputs, canvasRunScopeAtom, NODE_OUTPUT_MAX_CHARS, NODE_OUTPUT_MAX_KEYS, runsAtom } from '../state/runs';
import type { RunRecord, Workflow, WorkflowEdge, WorkflowNode } from '../types';

describe('classifyOutput', () => {
  it.each([
    ['HELLO BIONODULO', 'scalar'],
    ['HELLO BIONODULO\nLINE2X', 'scalar'],
    [43, 'scalar'],
    [false, 'scalar'],
    [null, 'scalar'],
    ['https://example.org/data/file.txt', 'scalar'],
    ['ACGT/TTGA', 'scalar'],
    ['/home/user/runs/r1/align/out.bam', 'path'],
    ['/home/user/runs/r1/outdir', 'path'],
    ['C:\\Users\\me\\runs\\r1\\report.html', 'path'],
    ['runs/r1/qc/sample_fastqc.zip', 'path'],
    ['/help me', 'scalar'],
    ['/ is the root', 'scalar'],
    ['/home/me/My Documents/report.html', 'path'],
    ['C:\\Users\\me\\My Runs\\r1', 'path'],
    ['\\\\server\\share\\run 1\\out.bam', 'path'],
    [['a', 'b'], 'other'],
    [{ path: 'x' }, 'other'],
  ] as const)('%j reads as %s', (value, kind) => {
    expect(classifyOutput(value)).toBe(kind);
  });

  it('labels a path chip with the file name', () => {
    expect(fileName('C:\\runs\\r1\\report.html')).toBe('report.html');
    expect(fileName('/runs/r1/outdir/')).toBe('outdir');
  });
});

describe('previewForOutput', () => {
  const report = 'D:/runs/r1/a/report.html';
  const data = 'D:/runs/r1/a/data.csv';
  const reportPreview = 'D:\\runs\\r1\\a\\report.html';

  it('gives the preview only to the file it shows', () => {
    expect(previewForOutput(report, reportPreview, [report, data])).toBe(reportPreview);
    expect(previewForOutput(data, reportPreview, [report, data])).toBeNull();
  });

  it('gives a node with one file its preview, even when the preview is a view made from it', () => {
    expect(previewForOutput(data, '/runs/r1/a/data_head.html', [data])).toBe('/runs/r1/a/data_head.html');
    expect(previewForOutput(data, '/runs/r1/a/data_head.html', [report, data])).toBeNull();
    expect(previewForOutput(data, null, [data])).toBeNull();
  });

  it('compares paths whatever separators they use', () => {
    expect(samePath('C:\\Runs\\out.bam', 'c:/runs/out.bam')).toBe(true);
    expect(samePath('/runs/Out.bam', '/runs/out.bam')).toBe(false);
    expect(samePath('/runs/outdir/', '/runs/outdir')).toBe(true);
  });
});

describe('capNodeOutputs', () => {
  it('keeps the first twelve outputs and cuts long text', () => {
    const many = Object.fromEntries(Array.from({ length: 20 }, (_, index) => [`p${index}`, index]));
    expect(Object.keys(capNodeOutputs(many)!)).toHaveLength(NODE_OUTPUT_MAX_KEYS);
    expect(capNodeOutputs({ text: 'y'.repeat(5000) })!.text).toHaveLength(NODE_OUTPUT_MAX_CHARS);
  });

  it('keeps scalars as they are and lists and objects as capped JSON text', () => {
    expect(capNodeOutputs({ n: 3, b: true, z: null, list: [1, 2], obj: { a: 1 } })).toEqual({
      n: 3, b: true, z: null, list: '[1,2]', obj: '{"a":1}',
    });
    expect(capNodeOutputs({ big: Array.from({ length: 2000 }, () => 'abc') })!.big).toHaveLength(NODE_OUTPUT_MAX_CHARS);
  });

  it('ignores outputs that are not a port map', () => {
    expect(capNodeOutputs(undefined)).toBeNull();
    expect(capNodeOutputs(['a'])).toBeNull();
    expect(capNodeOutputs('text')).toBeNull();
  });
});

describe('failure text', () => {
  it('drops the engine prefix and keeps the first line', () => {
    const raw = 'Execution failed for math_1: Division by zero\nTraceback (most recent call last):';
    expect(failureReason(raw)).toBe('Division by zero\nTraceback (most recent call last):');
    expect(firstLine(failureReason(raw))).toBe('Division by zero');
    expect(failureReason('Plain reason')).toBe('Plain reason');
  });
});

describe('nodeParamsHash', () => {
  it('ignores key order and notices a changed value', () => {
    const hash = (params: Record<string, unknown> | undefined) => nodeParamsHash({ type: 'math', params: params! });
    expect(hash({ a: 1, b: { c: 2, d: 3 } })).toBe(hash({ b: { d: 3, c: 2 }, a: 1 }));
    expect(hash({ a: 1 })).not.toBe(hash({ a: 2 }));
    expect(hash(undefined)).toBe(hash({}));
  });
});

describe('staleNodes', () => {
  const link = (from: string, to: string, input = 'in') => ({ id: `${from}-${to}-${input}`, from: { node: from, output: 'out' }, to: { node: to, input } });
  const step = (id: string, patch: Partial<WorkflowNode> = {}): WorkflowNode => ({ id, type: 'math', position: [0, 0], params: {}, ...patch });
  const flow = (nodes: WorkflowNode[], edges: WorkflowEdge[]) => ({ id: 'wf', nodes, edges }) as unknown as Workflow;
  const staleAfter = (before: Workflow, now: Workflow) => [...staleNodes(
    { node_params_hash: workflowParamsHashes(before), node_links_hash: workflowLinksHashes(before) } as RunRecord, now,
  )].sort();

  it('looks into a subgraph for what a run uses, and not for where its steps stand or what they are called', () => {
    // A subgraph in a subgraph, each with two linked steps, and two steps behind the outer one.
    const inside = (deep: Partial<WorkflowNode>, near: Partial<WorkflowNode> = {}, links = [link('one', 'nested')], more: WorkflowNode[] = []) => flow([
      step('host', { type: 'subgraph', params: { workflow: { name: 'Part', nodes: [
        step('one', near),
        step('nested', { type: 'subgraph', params: { workflow: { nodes: [step('x', deep), step('y')], edges: [link('x', 'y')] } } }),
        ...more,
      ], edges: links } } }),
      step('b'), step('c'),
    ], [link('host', 'b'), link('b', 'c')]);
    const before = inside({ params: { n: 1 } });
    const looks: Partial<WorkflowNode> = { position: [90, 40], ui: { title: 'Mine', color: '#ff0000', width: 400, collapsed: true } };

    expect(staleAfter(before, inside({ params: { n: 1 } }))).toEqual([]);
    expect(staleAfter(before, inside({ params: { n: 1 } }, looks))).toEqual([]);
    expect(staleAfter(before, inside({ params: { n: 1 }, ...looks }))).toEqual([]);
    expect(staleAfter(before, inside({ params: { n: 1 } }, {}, undefined, [step('note', { type: 'note' }), step('frame', { type: 'group' })]))).toEqual([]);

    const behind = ['b', 'c', 'host'];
    expect(staleAfter(before, inside({ params: { n: 2 } }))).toEqual(behind);
    expect(staleAfter(before, inside({ params: { n: 1 } }, { params: { n: 2 } }))).toEqual(behind);
    expect(staleAfter(before, inside({ params: { n: 1 }, type: 'debug' }))).toEqual(behind);
    expect(staleAfter(before, inside({ params: { n: 1 }, ui: { muted: true } }))).toEqual(behind);
    expect(staleAfter(before, inside({ params: { n: 1 } }, { ui: { bypassed: true } }))).toEqual(behind);
    expect(staleAfter(before, inside({ params: { n: 1 } }, {}, []))).toEqual(behind);
    expect(staleAfter(before, inside({ params: { n: 1 } }, {}, undefined, [step('new')]))).toEqual(behind);

    // What a reroute passes on comes from the step in front of it.
    const through = (from: string) => inside({}, {}, [link(from, 'dot'), link('dot', 'nested')], [step('two'), step('dot', { type: 'reroute' })]);
    expect(staleAfter(through('one'), through('one'))).toEqual([]);
    expect(staleAfter(through('one'), through('two'))).toEqual(behind);
  });

  it('notices that the links into one input change places, and not that links into other inputs do', () => {
    const nodes = [step('a'), step('b'), step('merge')];
    const [first, second, other] = [link('a', 'merge', 'files'), link('b', 'merge', 'files'), link('a', 'merge', 'names')];
    const before = flow(nodes, [first, second, other]);
    expect(staleAfter(before, flow(nodes, [second, first, other]))).toEqual(['merge']);
    expect(staleAfter(before, flow(nodes, [other, first, second]))).toEqual([]);
  });
});

describe('nodeResultAtomFamily', () => {
  const workflow = (params: Record<string, unknown>) => ({
    id: 'wf', name: 'wf', version: '1', app: 'BioNodulo', edges: [],
    nodes: [
      { id: 'up', type: 'string_operations', position: [0, 0], params },
      { id: 'math', type: 'math', position: [0, 0], params: {} },
      { id: 'debug', type: 'debug', position: [0, 0], params: {} },
      { id: 'idle', type: 'debug', position: [0, 0], params: {} },
    ],
  }) as unknown as Workflow;

  function storeWith(run: RunRecord, current: Workflow) {
    const store = createStore();
    store.set(runsAtom, [run]);
    store.set(canvasRunScopeAtom, { workflow: current, editorMode: false, cloudSources: new Map() });
    return store;
  }

  const submitted = workflow({ operation: 'upper' });
  const run: RunRecord = {
    run_id: 'r1', workflow_id: 'wf', status: 'error', workflow_name: 'wf', execution_plan: ['up', 'math', 'debug'],
    node_statuses: [
      { node_id: 'up', status: 'completed', started_at: '2026-11-12T10:00:00.000Z', ended_at: '2026-11-12T10:00:01.000Z' },
      { node_id: 'math', status: 'error', error: 'Execution failed for math: Division by zero' },
      { node_id: 'debug', status: 'skipped', skip_reason: 'upstream-failed' },
    ],
    node_outputs: { up: { result: 'HELLO' } },
    node_params_hash: workflowParamsHashes(submitted),
    previews: {}, artifacts: {},
  };

  it('gives each node its own status, reason and outputs, and nothing to a node that never ran', () => {
    const store = storeWith(run, submitted);
    expect(store.get(nodeResultAtomFamily('up'))).toMatchObject({
      status: 'completed', outputs: { result: 'HELLO' }, stale: false, startedAt: '2026-11-12T10:00:00.000Z',
    });
    expect(store.get(nodeResultAtomFamily('math'))).toMatchObject({ status: 'error', error: 'Division by zero' });
    expect(store.get(nodeResultAtomFamily('debug'))).toMatchObject({ status: 'skipped', skipReason: 'upstream-failed', failedNodeId: 'math' });
    expect(store.get(nodeResultAtomFamily('idle'))).toBeNull();
  });

  it('marks a result stale once the node parameters change after submission', () => {
    const store = storeWith(run, workflow({ operation: 'lower' }));
    expect(store.get(nodeResultAtomFamily('up'))?.stale).toBe(true);
    expect(store.get(nodeResultAtomFamily('math'))?.stale).toBe(false);
  });
});
