// The shipped templates open with no node lying on another, at the top level
// and at every level inside their subgraph nodes. Node boxes come from the
// estimate the thumbnails use (utils/workflowThumbnail), which errs towards a
// taller node than the canvas draws, at the default parameter density; widths
// are the canvas's. A frame contains nodes, so a node inside a frame is not an
// overlap, but a node on a frame's title is. The boundary panels of a level
// are placed outside its nodes (utils/subgraphView), so they are not checked.
import { describe, expect, it } from 'vitest';
import rawMetadata from '../../../bionodulo/nodes/node_metadata.json';
import { normalizeObjectInfo } from '../hooks/data/useObjectInfo';
import type { ObjectInfo, Workflow, WorkflowNode } from '../types';
import { GROUP_DEFAULT_SIZE } from '../utils/nodeColor';
import {
  NODE_HEADER_H, NODE_NOTE_TEXT_W, NODE_NOTE_WIDTH, NODE_TEXT_BOX_TEXT_W, NODE_WIDTH, wrappedLineCount,
} from '../utils/nodeLayout';
import { estimateNodeHeight } from '../utils/workflowThumbnail';

const templates = import.meta.glob<Workflow>('../../../templates/*.json', { eager: true, import: 'default' });
const catalogue = normalizeObjectInfo(rawMetadata);

interface Box { id: string; x: number; y: number; w: number; h: number }

function nodeWidth(node: WorkflowNode): number {
  if (node.type === 'reroute') return 20;
  return node.ui?.width ?? (node.type === 'note' ? NODE_NOTE_WIDTH : NODE_WIDTH);
}

function boxesOf(workflow: Workflow, objectInfo: ObjectInfo): { nodes: Box[]; frames: Box[] } {
  const linked = new Map<string, string[]>();
  for (const edge of workflow.edges ?? []) linked.set(edge.to.node, [...(linked.get(edge.to.node) ?? []), edge.to.input]);
  const nodes: Box[] = [];
  const frames: Box[] = [];
  for (const node of workflow.nodes) {
    const [x, y] = node.position;
    if (node.type === 'group') {
      frames.push({ id: node.id, x, y, w: node.ui?.width ?? GROUP_DEFAULT_SIZE.width, h: node.ui?.height ?? GROUP_DEFAULT_SIZE.height });
      continue;
    }
    const meta = objectInfo[node.type] ?? node.node_info ?? null;
    nodes.push({ id: node.id, x, y, w: nodeWidth(node), h: estimateNodeHeight(node, meta, linked.get(node.id) ?? []) });
  }
  return { nodes, frames };
}

function overlaps(a: Box, b: Box): boolean {
  return a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
}

/** Every pair of nodes whose boxes overlap, and every node on the title of a frame. */
function layoutCollisions(workflow: Workflow, objectInfo: ObjectInfo = catalogue): string[] {
  const { nodes, frames } = boxesOf(workflow, objectInfo);
  const found: string[] = [];
  for (let i = 0; i < nodes.length; i++) {
    for (let j = i + 1; j < nodes.length; j++) {
      if (overlaps(nodes[i], nodes[j])) found.push(`${nodes[i].id} x ${nodes[j].id}`);
    }
  }
  for (const frame of frames) {
    const title = { ...frame, h: NODE_HEADER_H };
    for (const node of nodes) if (overlaps(node, title)) found.push(`${node.id} on the title of ${frame.id}`);
  }
  return found;
}

/** The workflow of every level a user can open: the top level and, depth first, the inside of each subgraph node. */
function levelsOf(workflow: Workflow, path: string[] = []): [string, Workflow][] {
  const levels: [string, Workflow][] = [[path.join('/'), workflow]];
  for (const inner of workflow.nodes) {
    const embedded = inner.type === 'subgraph' ? inner.params?.workflow as Workflow | undefined : undefined;
    if (embedded?.nodes) levels.push(...levelsOf(embedded, [...path, inner.id]));
  }
  return levels;
}

function node(id: string, type: string, position: [number, number], params: Record<string, unknown> = {}): WorkflowNode {
  return { id, type, position, params };
}

function workflowOf(nodes: WorkflowNode[]): Workflow {
  return { id: 'wf', version: '2.0', app: 'bionodulo', name: 'Layout', nodes, edges: [] } as unknown as Workflow;
}

describe('shipped template layouts', () => {
  const names = Object.keys(templates).map(path => path.split('/').pop()!).sort();

  it('finds every shipped template', () => {
    expect(names.length).toBeGreaterThanOrEqual(23);
    expect(names).toContain('robust_designer.json');
  });

  it.each(Object.entries(templates).map(([path, workflow]) => [path.split('/').pop()!, workflow] as const))(
    '%s opens with no node on another at any level',
    (_name, workflow) => {
      const found = levelsOf(workflow).flatMap(([level, inner]) =>
        layoutCollisions(inner).map(collision => (level ? `${level}: ${collision}` : collision)));
      expect(found).toEqual([]);
    },
  );

  it('opens every level of ROBUST Designer', () => {
    const robust = Object.entries(templates).find(([path]) => path.endsWith('/robust_designer.json'))![1];
    expect(levelsOf(robust).map(([level]) => level)).toEqual([
      '', 'e1', 'e1/d1_ev', 'e1_aug', 'e1_aug/da_ev', 'e2', 'e2/b1_ev', 'e2/b2_ev', 'e2/b3_ev', 'e2/dv_ev',
      'e3', 'e3/ev_e3', 'e3/ev_ov', 'e4',
    ]);
  });
});

describe('layout collisions', () => {
  it('finds String nodes stacked closer than their text boxes are tall', () => {
    const value = 'insulin\tdata/insulin_nm000207.fasta';
    const stacked = workflowOf([
      node('a', 'string_primitive', [0, 0], { value }),
      node('b', 'string_primitive', [0, 60], { value }),
      node('c', 'string_primitive', [400, 0], { value }),
    ]);
    expect(layoutCollisions(stacked)).toEqual(['a x b']);
  });

  it('counts a note at the canvas width of a note', () => {
    const notes = workflowOf([
      node('note', 'note', [0, 0], { text: 'Read me' }),
      node('beside', 'string_primitive', [NODE_WIDTH + 20, 0], { value: 'x' }),
    ]);
    expect(layoutCollisions(notes)).toEqual(['note x beside']);
  });

  it('finds nodes on each other inside a subgraph node', () => {
    const inner = workflowOf([
      node('a', 'string_primitive', [0, 0], { value: 'x' }),
      node('b', 'string_primitive', [0, 40], { value: 'x' }),
    ]);
    const outer = workflowOf([{ ...node('sub', 'subgraph', [0, 0]), params: { workflow: inner } }]);
    expect(levelsOf(outer).map(([level, wf]) => [level, layoutCollisions(wf)])).toEqual([['', []], ['sub', ['a x b']]]);
  });

  it('lets a frame hold nodes but not under its title', () => {
    const frame = { ...node('frame', 'group', [0, 0]), ui: { width: 600, height: 400 } };
    expect(layoutCollisions(workflowOf([frame, node('inside', 'string_primitive', [40, 60], { value: 'x' })]))).toEqual([]);
    expect(layoutCollisions(workflowOf([frame, node('title', 'string_primitive', [40, 10], { value: 'x' })])))
      .toEqual(['title on the title of frame']);
  });
});

// Line counts measured in the editor at 100 % (12 px Inter): the estimate is
// never short of them and at most a line over.
describe('wrapped line count', () => {
  it.each([
    ['egfp\tdata/egfp_u55762.fasta', 1],
    ['insulin\tdata/insulin_nm000207.fasta', 2],
    ['luc\tdata/luc_m15077.fasta', 1],
    ['rbd\tdata/rbd_nc045512_22517_23185.fasta', 3],
    ['{"cai":1.0,"structure":1.0,"gc":1.0,"immune":1.0,"mirna":1.0}', 2],
    ['{"cai":"scores_1","structure":"scores_2","gc":"scores_3","immune":"scores_4","mirna":"scores_5","learned":"scores_6"}', 4],
  ])('wraps %j in a text box in about %i lines', (text, measured) => {
    const lines = wrappedLineCount(text, NODE_TEXT_BOX_TEXT_W);
    expect(lines).toBeGreaterThanOrEqual(measured);
    expect(lines).toBeLessThanOrEqual(measured + 1);
  });

  it('keeps line breaks and wraps long paragraphs of a note', () => {
    expect(wrappedLineCount('', NODE_NOTE_TEXT_W)).toBe(1);
    expect(wrappedLineCount('a\n\nb', NODE_NOTE_TEXT_W)).toBe(3);
    const words = Array.from({ length: 40 }, () => 'word').join(' ');
    expect(wrappedLineCount(words, NODE_NOTE_TEXT_W)).toBeGreaterThan(3);
  });

  it('breaks a word longer than a line', () => {
    expect(wrappedLineCount('x'.repeat(60), NODE_TEXT_BOX_TEXT_W)).toBe(3);
  });
});
