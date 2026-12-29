// The frames of the shipped templates hold exactly the nodes they are meant
// to: the canvas's own rule (settleFrames: a node belongs to the innermost
// frame that covers at least half of it) would keep every node where it is
// and grow no frame. Frames do not overlap, and no level lists frames as
// groups the way older builds did. Node boxes come from the estimate the
// layout test uses, which errs towards a taller node than the canvas draws.
import { describe, expect, it } from 'vitest';
import rawMetadata from '../../../bionodulo/nodes/node_metadata.json';
import { settleFrames } from '../components/canvas/model/groups';
import { remapTemplateWorkflow } from '../features/templates/templateIds';
import { normalizeObjectInfo } from '../hooks/data/useObjectInfo';
import type { Workflow, WorkflowNode } from '../types';
import { GROUP_DEFAULT_SIZE } from '../utils/nodeColor';
import { NODE_NOTE_WIDTH, NODE_WIDTH } from '../utils/nodeLayout';
import { estimateNodeHeight } from '../utils/workflowThumbnail';

const templates = import.meta.glob<Workflow>('../../../templates/*.json', { eager: true, import: 'default' });
const catalogue = normalizeObjectInfo(rawMetadata);

interface Rect { x: number; y: number; w: number; h: number }

function levelsOf(workflow: Workflow, path: string[] = []): [string, Workflow][] {
  const levels: [string, Workflow][] = [[path.join('/'), workflow]];
  for (const inner of workflow.nodes) {
    const embedded = inner.type === 'subgraph' ? inner.params?.workflow as Workflow | undefined : undefined;
    if (embedded?.nodes) levels.push(...levelsOf(embedded, [...path, inner.id]));
  }
  return levels;
}

function sizer(workflow: Workflow): (node: WorkflowNode) => { width: number; height: number } {
  const linked = new Map<string, string[]>();
  for (const edge of workflow.edges ?? []) linked.set(edge.to.node, [...(linked.get(edge.to.node) ?? []), edge.to.input]);
  return node => {
    if (node.type === 'group') return { width: node.ui?.width ?? GROUP_DEFAULT_SIZE.width, height: node.ui?.height ?? GROUP_DEFAULT_SIZE.height };
    const width = node.type === 'reroute' ? 20 : node.ui?.width ?? (node.type === 'note' ? NODE_NOTE_WIDTH : NODE_WIDTH);
    return { width, height: estimateNodeHeight(node, catalogue[node.type] ?? node.node_info ?? null, linked.get(node.id) ?? []) };
  };
}

function rectOf(node: WorkflowNode, sizeOf: ReturnType<typeof sizer>): Rect {
  const { width, height } = sizeOf(node);
  return { x: node.position[0], y: node.position[1], w: width, h: height };
}

/** The share of `node` that `frame` covers. */
function covered(node: Rect, frame: Rect): number {
  const w = Math.max(0, Math.min(node.x + node.w, frame.x + frame.w) - Math.max(node.x, frame.x));
  const h = Math.max(0, Math.min(node.y + node.h, frame.y + frame.h) - Math.max(node.y, frame.y));
  return (w * h) / (node.w * node.h);
}

/** Everything about a level's frames that is not as the canvas would keep it. */
function frameProblems(workflow: Workflow): string[] {
  const sizeOf = sizer(workflow);
  const frames = workflow.nodes.filter(node => node.type === 'group');
  const others = workflow.nodes.filter(node => node.type !== 'group');
  const problems: string[] = [];
  for (let i = 0; i < frames.length; i++) {
    for (const other of frames.slice(i + 1)) {
      if (covered(rectOf(frames[i], sizeOf), rectOf(other, sizeOf)) > 0) problems.push(`${frames[i].id} overlaps ${other.id}`);
    }
  }
  const index = new Map(workflow.nodes.map((node, at) => [node.id, at]));
  for (const node of others) {
    const box = rectOf(node, sizeOf);
    for (const frame of frames) {
      const share = covered(box, rectOf(frame, sizeOf));
      if (node.parentId === frame.id && share <= 0.5) problems.push(`${node.id} is covered ${share.toFixed(2)} by its frame ${frame.id}`);
      if (node.parentId !== frame.id && share >= 0.5) problems.push(`${node.id} is half covered by ${frame.id}, not its frame`);
    }
    if (node.parentId && !frames.some(frame => frame.id === node.parentId)) problems.push(`${node.id} names a missing frame`);
    if (node.parentId && index.get(node.parentId)! > index.get(node.id)!) problems.push(`${node.id} is listed before its frame`);
  }
  // Settled as after a move of every node, nothing changes: no node changes frame, no frame grows.
  const settled = settleFrames(workflow.nodes, new Set(others.map(node => node.id)), sizeOf);
  settled.forEach((node, at) => {
    const before = workflow.nodes[at];
    if (node.parentId !== before.parentId) problems.push(`${node.id} would move from ${before.parentId ?? 'no frame'} to ${node.parentId ?? 'no frame'}`);
    if (node.type === 'group' && JSON.stringify([node.position, node.ui]) !== JSON.stringify([before.position, before.ui])) {
      problems.push(`${node.id} would grow`);
    }
  });
  return problems;
}

const shipped = Object.entries(templates).map(([path, workflow]) => [path.split('/').pop()!, workflow] as const);
const robust = templates['../../../templates/robust_designer.json'];

describe('frames of the shipped templates', () => {
  it.each(shipped)('%s keeps every node in the frame the canvas gives it, at every level', (_name, workflow) => {
    expect(levelsOf(workflow).flatMap(([level, inner]) =>
      frameProblems(inner).map(problem => (level ? `${level}: ${problem}` : problem)))).toEqual([]);
  });

  it.each(shipped)('%s stores its frames as frame nodes, not as a list of groups', (_name, workflow) => {
    const listed = (level: Workflow) => (level as Workflow & { groups?: unknown[] }).groups?.length;
    expect(levelsOf(workflow).flatMap(([level, inner]) => (listed(inner) ? [level || 'top'] : []))).toEqual([]);
  });
});

describe('the phases of ROBUST Designer', () => {
  const frames = robust.nodes.filter(node => node.type === 'group');
  const membersOf = (id: string) => robust.nodes.filter(node => node.parentId === id).map(node => node.id).sort();

  it('are seven frames with the names and colours their author gave them', () => {
    expect(frames.map(frame => [frame.id, frame.ui?.title, frame.ui?.color])).toEqual([
      ['g0_gate', '0 · Accession Gate', '#f59e0b'],
      ['g1_cfg', '1 · Campaign Config', '#f59e0b'],
      ['g2_e1', '2 · E1 Campaign (+ learned-member rerun)', '#3b82f6'],
      ['g3_e2', '3 · E2 Baselines', '#10b981'],
      ['g4_e3', '4 · E3 Learned Evaluator', '#10b981'],
      ['g5_e4', '5 · E4 m6A Validation (GPU)', '#8b5cf6'],
      ['g6_export', '6 · Export', '#ef4444'],
    ]);
  });

  it('each hold the nodes of their phase, and the overview notes stay outside', () => {
    expect(membersOf('g0_gate')).toEqual(['gate', 'gate_halt', 'gate_manifest']);
    expect(membersOf('g1_cfg')).toEqual(['cfg', 'note_cfg', ...robust.nodes.filter(node => node.id.startsWith('cfg_')).map(node => node.id)].sort());
    expect(membersOf('g1_cfg')).toHaveLength(23);
    expect(membersOf('g2_e1')).toEqual(['e1', 'e1_aug']);
    expect(membersOf('g3_e2')).toEqual(['e2', 'note_ld']);
    expect(membersOf('g4_e3')).toEqual(['constructs_in', 'e3', 'note_persist', 'ov_in']);
    expect(membersOf('g5_e4')).toEqual(['e4', 'note_gpu', 'note_pod5']);
    expect(membersOf('g6_export')).toEqual(['note_export', 'x']);
    expect(robust.nodes.filter(node => node.type !== 'group' && !node.parentId).map(node => node.id).sort())
      .toEqual(['note_bars', 'note_overview', 'note_seeds', 'note_wt1']);
  });

  it('keep their members when the template is opened with fresh node ids', () => {
    const opened = remapTemplateWorkflow(structuredClone(robust));
    const byId = new Map(opened.nodes.map(node => [node.id, node]));
    const titleOfFrame = (node: WorkflowNode) => (node.parentId ? byId.get(node.parentId)?.ui?.title : undefined);
    const before = robust.nodes.map(node => robust.nodes.find(frame => frame.id === node.parentId)?.ui?.title);
    expect(opened.nodes.map(titleOfFrame)).toEqual(before);
    expect(opened.nodes.some(node => frames.some(frame => frame.id === node.id || frame.id === node.parentId))).toBe(false);
    expect(frameProblems(opened)).toEqual([]);
  });
});

describe('frame problems', () => {
  const frame = (id: string, x: number, y: number, width: number, height: number): WorkflowNode =>
    ({ id, type: 'group', position: [x, y], params: {}, ui: { title: id, width, height } });
  const tool = (id: string, x: number, y: number, parentId?: string): WorkflowNode =>
    ({ id, type: 'string_primitive', position: [x, y], params: { value: 'x' }, ...(parentId ? { parentId } : {}) });
  const problemsOf = (nodes: WorkflowNode[]) => frameProblems({ nodes, edges: [] } as unknown as Workflow);

  it('accepts a node well inside its frame', () => {
    expect(problemsOf([frame('f', 0, 0, 400, 300), tool('a', 40, 60, 'f')])).toEqual([]);
  });

  it('finds a node half covered by a frame it is not in', () => {
    expect(problemsOf([frame('f', 0, 0, 400, 300), tool('a', 40, 60)])).toEqual([
      'a is half covered by f, not its frame',
      'a would move from no frame to f',
    ]);
  });

  it('finds a member mostly outside its frame, and frames on each other', () => {
    expect(problemsOf([frame('f', 0, 0, 400, 300), frame('g', 300, 0, 400, 300), tool('a', 600, 1000, 'f')])).toEqual([
      'f overlaps g',
      'a is covered 0.00 by its frame f',
      'a would move from f to no frame',
    ]);
  });

  it('finds a frame that would grow to hold its member', () => {
    expect(problemsOf([frame('f', 0, 0, 400, 300), tool('a', 200, 60, 'f')])).toEqual(['f would grow']);
  });
});
