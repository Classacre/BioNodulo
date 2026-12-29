import { describe, expect, it } from 'vitest';
import { checkGraph } from '../features/issues/graphChecks';
import type { ObjectInfo, WorkflowEdge, WorkflowNode } from '../types';

const objectInfo: ObjectInfo = {
  fastp: {
    id: 'fastp', display_name: 'fastp', category: 'QC',
    input_types: {
      required: {
        reads: { type: 'FASTQ' },
        adapter: { type: 'STRING' },
        threads: { type: 'INT', default: 3 },
        mode: { type: 'STRING', options: ['se', 'pe'], default: 'se' },
        index: { type: 'STRING', displayOptions: { show: { mode: 'pe' } } },
      },
      optional: { extra: { type: 'STRING' } },
    },
    return_types: ['FASTQ'],
    return_names: ['trimmed'],
  },
  reader: { id: 'reader', display_name: 'Reader', category: 'IO', return_types: ['FASTQ'], return_names: ['reads'] },
  input_file: {
    id: 'input_file', display_name: 'Input file', category: 'IO',
    input_types: { required: { file: { type: 'FILE', brings_in: 'file' } } }, return_types: ['FILE'], return_names: ['file'],
  },
};

function node(id: string, type: string, params: Record<string, unknown> = {}, ui: WorkflowNode['ui'] = {}): WorkflowNode {
  return { id, type, position: [0, 0], params, ui };
}

function edge(from: string, output: string, to: string, input: string): WorkflowEdge {
  return { id: `${from}-${to}-${input}`, from: { node: from, output }, to: { node: to, input } };
}

const summary = (issues: ReturnType<typeof checkGraph>) => issues.map(issue => [
  issue.kind, issue.severity, issue.nodeId, issue.input, issue.message.key, issue.message.values?.input, issue.path ?? [],
]);

describe('checkGraph', () => {
  it('asks for a link into a required input nothing feeds, and a value for an empty required parameter', () => {
    const issues = checkGraph({ nodes: [node('trim', 'fastp', {})], edges: [] }, objectInfo);

    expect(summary(issues)).toEqual([
      ['connection', 'blocker', 'trim', 'reads', 'issues.connect', 'Reads', []],
      ['value', 'blocker', 'trim', 'adapter', 'issues.set', 'Adapter', []],
    ]);
    expect(issues[0]).toMatchObject({ id: 'connection:trim:reads', title: 'fastp' });
  });

  it('counts a link, a value and a default as filled, empty text included, as the engine does', () => {
    const linked = checkGraph({
      nodes: [node('src', 'reader'), node('trim', 'fastp', { adapter: 'AGATCGG', threads: 8 }, { title: 'Trim reads' })],
      edges: [edge('src', 'reads', 'trim', 'reads')],
    }, objectInfo);
    expect(linked).toEqual([]);

    // A step may take empty text on purpose, so it stops nothing. Where the step does not say so, it is a warning.
    const blank = checkGraph({
      nodes: [node('src', 'reader'), node('trim', 'fastp', { adapter: '', mode: '' })],
      edges: [edge('src', 'reads', 'trim', 'reads')],
    }, objectInfo);
    expect(blank.map(({ input, severity, message }) => [input, severity, message.key])).toEqual([['adapter', 'warning', 'issues.emptyField']]);

    // A value taken back (stored as nothing) is no value.
    const cleared = checkGraph({
      nodes: [node('src', 'reader'), node('trim', 'fastp', { adapter: undefined })],
      edges: [edge('src', 'reads', 'trim', 'reads')],
    }, objectInfo);
    expect(summary(cleared).map(row => row[3])).toEqual(['adapter']);
  });

  it('lets every shipped template through except where it really lacks an input', async () => {
    const { readFileSync, readdirSync } = await import('node:fs');
    const { join, resolve } = await import('node:path');
    const { normalizeObjectInfo } = await import('../hooks/data/useObjectInfo');
    const { default: raw } = await import('../../../bionodulo/nodes/node_metadata.json');
    const catalogue = normalizeObjectInfo(raw);
    const dir = resolve(process.cwd(), '../templates');
    const blocked = readdirSync(dir).filter(name => name.endsWith('.json')).flatMap(name => {
      const workflow = JSON.parse(readFileSync(join(dir, name), 'utf8')) as { nodes?: WorkflowNode[]; edges?: WorkflowEdge[] };
      return checkGraph({ nodes: workflow.nodes ?? [], edges: workflow.edges ?? [] }, catalogue).map(issue => `${name} ${issue.nodeId}.${issue.input}`);
    });
    expect(blocked).toEqual([]);
  });

  it('checks only the inputs the node shows for its other values', () => {
    const shown = checkGraph({
      nodes: [node('src', 'reader'), node('trim', 'fastp', { adapter: 'A', mode: 'pe' })],
      edges: [edge('src', 'reads', 'trim', 'reads')],
    }, objectInfo);
    expect(summary(shown).map(row => row[3])).toEqual(['index']);
  });

  it('asks for a file on an input file node as a value, not a link, and takes no blank path for one', () => {
    for (const params of [{}, { file: '' }, { file: '  ' }]) {
      expect(summary(checkGraph({ nodes: [node('in', 'input_file', params)], edges: [] }, objectInfo))).toEqual([
        ['value', 'blocker', 'in', 'file', 'issues.set', 'File', []],
      ]);
    }
    expect(checkGraph({ nodes: [node('in', 'input_file', { file: 'reads.fq' })], edges: [] }, objectInfo)).toEqual([]);
  });

  it('takes the empty text a new node stores in a connection point for nothing', () => {
    // The editor fills every required input of a new node, a point with "".
    expect(summary(checkGraph({ nodes: [node('trim', 'fastp', { reads: '', adapter: 'A' })], edges: [] }, objectInfo)))
      .toEqual([['connection', 'blocker', 'trim', 'reads', 'issues.connect', 'Reads', []]]);
  });

  it('leaves out muted, bypassed and drawing-only nodes, and nodes of an unknown type', () => {
    const issues = checkGraph({
      nodes: [
        node('muted', 'fastp', {}, { muted: true }),
        node('bypassed', 'fastp', {}, { bypassed: true }),
        { ...node('saved-muted', 'fastp'), meta: { muted: true } } as WorkflowNode,
        node('note', 'note', { text: '' }),
        node('frame', 'group'),
        node('dot', 'reroute'),
        node('gone', 'not_in_catalogue'),
      ],
      edges: [],
    }, objectInfo);
    expect(issues).toEqual([]);
  });

  it('reports a node inside a subgraph with its path, and a port of the subgraph that its inner input needs', () => {
    const inner = {
      nodes: [node('src', 'reader'), node('trim', 'fastp'), node('deep', 'subgraph', {
        workflow: { nodes: [node('qc', 'fastp', { adapter: 'A' })], edges: [] }, input_ports: [], output_ports: [],
      })],
      edges: [edge('src', 'reads', 'trim', 'reads')],
    };
    const host = node('sub', 'subgraph', {
      workflow: inner,
      input_ports: [{ name: 'sample', innerNodeId: 'trim', innerSlot: 'adapter' }],
      output_ports: [],
    }, { title: 'Trimming' });

    const open = checkGraph({ nodes: [host], edges: [] }, objectInfo);
    expect(summary(open)).toEqual([
      // The inner input is fed through the port, so the port is what to connect:
      // named by the input it leads to and that input's node, not by its stored name.
      ['connection', 'blocker', 'sub', 'sample', 'issues.connectPort', 'Adapter', []],
      ['connection', 'blocker', 'qc', 'reads', 'issues.connect', 'Reads', ['sub', 'deep']],
    ]);
    expect(open[0].title).toBe('Trimming');
    expect(open[0].message.values?.node).toBe('fastp');

    const fed = checkGraph({ nodes: [node('src', 'reader'), host], edges: [edge('src', 'reads', 'sub', 'sample')] }, objectInfo);
    expect(summary(fed).map(row => [row[2], row[6]])).toEqual([['qc', ['sub', 'deep']]]);
  });

  it('leaves the inside of a muted subgraph alone', () => {
    const muted = node('sub', 'subgraph', {
      workflow: { nodes: [node('trim', 'fastp')], edges: [] }, input_ports: [], output_ports: [],
    }, { muted: true });
    expect(checkGraph({ nodes: [muted], edges: [] }, objectInfo)).toEqual([]);
  });
});
