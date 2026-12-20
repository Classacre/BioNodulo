// The frames an older workflow's groups become are a function of what is
// stored, and of nothing else: not of the node catalogue, which a cloud row
// keeps on its nodes and a room does not, not of a person's settings, and not
// of the order the groups come in, which a room does not keep. So a tab and a
// room, and two people, read the same frames from the same content.
import { afterEach, describe, expect, it } from 'vitest';
import * as Y from 'yjs';
import { rowToWorkflow } from '../api/website';
import { docContentId, docToWorkflow, moveLegacyGroupsIntoNodes, roomContentId } from '../collab/yjsDoc';
import { framesFromLegacyGroups } from '../features/workflow/legacyGroups';
import { normalizeWorkflow } from '../features/workflow/openWorkflow';
import { getSetting, setSetting } from '../settings/store';
import type { NodeMetadata, Workflow, WorkflowNode } from '../types';

const density = getSetting('bionodulo.canvas.paramDensity');
afterEach(() => setSetting('bionodulo.canvas.paramDensity', density));

/** A catalogue entry of a tall node: ten inputs and six options. */
const TALL = {
  id: 'align', display_name: 'Align', category: 'alignment',
  input_types: {
    required: Object.fromEntries(Array.from({ length: 10 }, (_, i) => [`in${i}`, { type: 'FASTQ' }])),
    optional: Object.fromEntries(Array.from({ length: 6 }, (_, i) => [`p${i}`, { type: 'INT', default: 1 }])),
  },
  return_names: ['bam'], return_types: ['BAM'],
} as unknown as NodeMetadata;

/** A catalogue entry like FastQC's: one input and three parameters. */
const FASTQC = {
  id: 'fastqc', display_name: 'FastQC', category: 'qc',
  input_types: {
    required: { reads: { type: 'FASTQ' } },
    optional: { threads: { type: 'INT', default: 2 }, kmers: { type: 'INT', default: 7 }, nogroup: { type: 'BOOLEAN', default: false } },
  },
  return_names: ['report'], return_types: ['HTML'],
} as unknown as NodeMetadata;

/** The tab a cloud row an older build saved opens as: its nodes carry their catalogue entry. */
function tabFromRow(nodes: WorkflowNode[], groups: unknown[]): Workflow {
  return normalizeWorkflow(rowToWorkflow({
    id: 'wf', name: 'Shared', description: null,
    definition: { version: '2.0', app: 'bionodulo', nodes, edges: [], groups, outputs: {} },
  } as never));
}

/** A room an older build kept the same content in: nodes without their catalogue entry, groups in a map by id. */
function roomOf(nodes: WorkflowNode[], groups: Array<Record<string, unknown>>): Y.Doc {
  const doc = new Y.Doc();
  doc.transact(() => {
    doc.getMap('meta').set('name', 'Shared');
    for (const { node_info: _info, ...node } of nodes) doc.getMap('nodes').set(node.id, JSON.parse(JSON.stringify(node)));
    for (const group of groups) doc.getMap('groups').set(String(group.id), group);
  });
  return doc;
}

const frameOf = (workflow: Workflow) => workflow.nodes.find(node => node.type === 'group');
const parentOf = (workflow: Workflow, id: string) => workflow.nodes.find(node => node.id === id)?.parentId;

describe('the frames of older groups come from the content alone', () => {
  it('a row with catalogue entries and a room with the same content give the same frames, for a tall node', () => {
    const member: WorkflowNode = { id: 'align_1', type: 'align', position: [40, 100], params: {}, node_info: TALL };
    const group = { id: 'g1', name: 'QC', position: [0, 0], width: 400, height: 300, color: '#f59e0b', collapsed: false };
    const tab = tabFromRow([member], [group]);
    const doc = roomOf([member], [group]);

    expect(parentOf(docToWorkflow(doc), 'align_1')).toBe(parentOf(tab, 'align_1'));
    expect(frameOf(docToWorkflow(doc))).toEqual(frameOf(tab));
    expect(docContentId(doc, tab)).toBe(roomContentId(tab));
    // Still the same after a writer moves the room's groups into its nodes.
    expect(moveLegacyGroupsIntoNodes(doc)).toBe(true);
    expect(docContentId(doc, tab)).toBe(roomContentId(tab));
  });

  it('an ordinary group the older assistant drew gives the same frame from a row and from a room', () => {
    const member: WorkflowNode = { id: 'qc_1', type: 'fastqc', position: [0, 0], params: {}, node_info: FASTQC };
    const group = {
      id: 'group_ab12cd34', name: 'QC', position: [-30, -56], width: 280, height: 200, color: '#6366f1', collapsed: false,
      node_ids: ['qc_1'],
    };
    const tab = tabFromRow([member], [group]);
    const doc = roomOf([member], [group]);

    expect(frameOf(docToWorkflow(doc))).toEqual(frameOf(tab));
    expect(parentOf(tab, 'qc_1')).toBe('group_ab12cd34');
    expect(docContentId(doc, tab)).toBe(roomContentId(tab));
    moveLegacyGroupsIntoNodes(doc);
    expect(docContentId(doc, tab)).toBe(roomContentId(tab));
  });

  it('gives the same frames whatever parameter density the person reading has set', () => {
    const fields = {
      id: 'fields', display_name: 'Fields', category: 'x',
      input_types: {
        required: { reads: { type: 'FASTQ' } },
        optional: Object.fromEntries(Array.from({ length: 12 }, (_, i) => [`p${i}`, { type: 'INT', default: 1 }])),
      },
      return_names: ['out'], return_types: ['FASTQ'],
    } as unknown as NodeMetadata;
    const member: WorkflowNode = { id: 'f_1', type: 'fields', position: [40, 120], params: {}, node_info: fields };
    const group = { id: 'g1', name: 'QC', position: [0, 0], width: 400, height: 300, color: '#f59e0b', collapsed: false };

    setSetting('bionodulo.canvas.paramDensity', 'compact');
    const compact = tabFromRow([member], [group]);
    setSetting('bionodulo.canvas.paramDensity', 'all');
    const all = tabFromRow([member], [group]);

    expect(all.nodes).toEqual(compact.nodes);
  });
});

describe('groups whose ids come out the same as node ids', () => {
  const box = (id: string, name: string, x: number, y: number) => ({ id, name, position: [x, y], width: 300, height: 200 });
  const COLLIDING = [
    box('qc/raw', 'Raw QC', 0, 0),
    box('qc:raw', 'Trimmed QC', 0, 400),
    box('Phase', 'Phase A', 600, 0),
    box('phase', 'Phase B', 600, 400),
  ];
  const read = (groups: unknown[]) => framesFromLegacyGroups({ nodes: [], edges: [], groups } as never) as Workflow;
  const idsByTitle = (workflow: Workflow) => Object.fromEntries(workflow.nodes.map(node => [node.ui?.title, node.id]));

  it('each become a frame with its own title, and reading the result again adds nothing', () => {
    const groups = [...COLLIDING, box('g1', 'First', 1200, 0), box('g1', 'Second', 1200, 400)];
    const converted = read(groups);
    expect(converted.nodes.map(node => [node.id, node.ui?.title])).toEqual([
      ['qc_raw', 'Raw QC'], ['qc_raw_frame', 'Trimmed QC'], ['Phase', 'Phase A'], ['phase_frame', 'Phase B'],
      ['g1', 'First'], ['g1_frame', 'Second'],
    ]);
    // An older editor that wrote the same list back: its groups were converted before.
    const again = framesFromLegacyGroups({ ...converted, groups } as never) as Workflow;
    expect(again.nodes).toEqual(converted.nodes);
  });

  it('get the same id for each title whatever order the groups are listed in', () => {
    expect(idsByTitle(read([...COLLIDING].reverse()))).toEqual(idsByTitle(read(COLLIDING)));
  });

  it('give a row and a room that keeps them in another order the same content', () => {
    const tab = tabFromRow([], COLLIDING);
    const doc = roomOf([], [...COLLIDING].reverse());
    expect(idsByTitle(docToWorkflow(doc))).toEqual(idsByTitle(tab));
    expect(docContentId(doc, tab)).toBe(roomContentId(tab));
  });
});
