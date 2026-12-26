// What a version brings into a workflow, what differs between the two, and how
// the comparison says it.
import { render, screen, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { VersionDiff } from '../features/versions/VersionDiff';
import { isSame, whatDiffers, withVersion, type DifferenceWords } from '../features/versions/versionContent';
import { normalizeWorkflow, type OpenWorkflow } from '../features/workflow/openWorkflow';
import { setLanguage } from '../i18n';
import type { ObjectInfo, WorkflowNode } from '../types';

const catalog = {
  bwa: {
    id: 'bwa', display_name: 'BWA-MEM', category: 'Alignment',
    input_types: { required: { threads: { type: 'INT' }, api_key: { type: 'STRING' } }, optional: { ref: { type: 'FILE', label: 'Reference genome' } } },
  },
  sort: { id: 'sort', display_name: 'Samtools sort', category: 'Alignment' },
} as unknown as ObjectInfo;
const words: DifferenceWords = { title: 'TITLE', type: 'TYPE', muted: 'MUTED', inside: 'INSIDE', look: 'LOOK' };

const node = (id: string, more: Partial<WorkflowNode> = {}): WorkflowNode => (
  { id, type: 'bwa', position: [0, 0], params: { threads: 2 }, ...more });
const link = (from: string, to: string, input = 'reads') => (
  { id: `${from}-${to}`, from: { node: from, output: 'bam' }, to: { node: to, input } });
const workflow = (nodes: WorkflowNode[], more: Partial<OpenWorkflow> = {}): OpenWorkflow => normalizeWorkflow({
  id: 'wf', version: '2.0', app: 'bionodulo', name: 'Now', description: 'Words', nodes, edges: [], outputs: {}, parameters: [], ...more,
});

describe('what a version brings', () => {
  const now = workflow([node('a')], {
    parameters: [{ name: 'p', type: 'INT', value: 1 }], comments: [{ id: 'c' }] as never,
  });

  it('brings the nodes, the links and the workflow parameters, and leaves the rest', () => {
    const { workflow: next, dropped } = withVersion(now, {
      name: 'Then', description: 'Other words', comments: [{ id: 'old' }], parameters: [],
      nodes: [node('b'), node('c')], edges: [link('b', 'c')],
    });
    expect(next.nodes.map(item => item.id)).toEqual(['b', 'c']);
    expect(next.edges).toHaveLength(1);
    expect(next).toMatchObject({ id: 'wf', name: 'Now', description: 'Words', comments: [{ id: 'c' }], parameters: [] });
    expect(dropped).toBe(0);
  });

  it('reads the maps of a room, whose parameters are in its meta; without any, the workflow keeps its own', () => {
    const maps = { nodes: { b: node('b') }, edges: {}, groups: {}, viewport: { x: 0 } };
    expect(withVersion(now, { ...maps, meta: { parameters: [{ name: 'q', type: 'INT' }] } }).workflow.parameters).toEqual([{ name: 'q', type: 'INT' }]);
    expect(withVersion(now, { ...maps, meta: {} }).workflow.parameters).toEqual(now.parameters);
  });

  it('turns the groups an older editor kept into frames', () => {
    const { workflow: next } = withVersion(now, {
      nodes: { a: node('a', { position: [20, 60] }) }, edges: [],
      groups: { g: { id: 'g', name: 'Older frame', position: [0, 0], width: 400, height: 300, color: '#22c55e', collapsed: false } },
    });
    expect('groups' in next).toBe(false);
    expect(next.nodes.map(item => [item.id, item.type, item.parentId])).toEqual([['g', 'group', undefined], ['a', 'bwa', 'g']]);
    expect(next.nodes[0].ui).toMatchObject({ title: 'Older frame', color: '#22c55e' });
  });

  it('leaves out links the editor cannot use, inside subgraphs too, and counts them', () => {
    const good = link('x', 'x');
    const inner = { nodes: [{ id: 'x', type: 'debug' }], edges: [good, { id: 'half', from: { node: 'x', output: 'o' } }] };
    const { workflow: next, dropped } = withVersion(now, {
      nodes: { s: { id: 's', type: 'subgraph', position: [0, 0], params: { workflow: inner } } }, edges: ['junk'],
    });
    expect(next.edges).toEqual([]);
    expect((next.nodes[0].params.workflow as { edges: unknown[] }).edges).toEqual([good]);
    expect(dropped).toBe(2);
  });
});

describe('what differs', () => {
  const differs = (then: OpenWorkflow, now: OpenWorkflow) => whatDiffers(then, now, catalog, words);

  it('names the nodes that came, went and changed, and the settings that did, never a value', () => {
    const then = workflow([node('a'), node('gone', { type: 'sort' }), node('same')]);
    const now = workflow([
      node('a', { params: { threads: 8, ref: 'hg38.fa', api_key: 'hunter2-secret' } }), node('same'),
      node('new', { ui: { title: 'My step' } }),
    ]);
    const difference = differs(then, now);
    expect(difference.added).toEqual([{ id: 'new', title: 'My step' }]);
    expect(difference.removed).toEqual([{ id: 'gone', title: 'Samtools sort' }]);
    expect(difference.changed).toEqual([{ id: 'a', title: 'BWA-MEM', settings: ['Threads', 'Reference genome', expect.stringMatching(/key/i)] }]);
    expect(JSON.stringify(difference)).not.toContain('hunter2');
    expect(isSame(difference)).toBe(false);
  });

  it('tells a node that only stands elsewhere from one that is set differently', () => {
    const then = workflow([node('a'), node('b'), node('c'), node('d')]);
    const now = workflow([
      node('a', { position: [90, 0] }),
      node('b', { position: [9, 9], ui: { muted: true, title: 'Named', color: '#fff' } }),
      // How far a node is opened is no change of the workflow.
      node('c', { ui: { paramsExpanded: 'all' } }),
      node('d', { type: 'sort' }),
    ]);
    const difference = differs(then, now);
    expect(difference.moved).toBe(1);
    expect(difference.changed).toEqual([
      { id: 'b', title: 'BWA-MEM', titleNow: 'Named', settings: ['MUTED', 'TITLE', 'LOOK'] },
      { id: 'd', title: 'BWA-MEM', titleNow: 'Samtools sort', settings: ['TYPE'] },
    ]);
  });

  it('says of a subgraph that the nodes inside changed', () => {
    const group = (threads: number) => node('s', { type: 'subgraph', params: { workflow: { nodes: [node('x', { params: { threads } })], edges: [] } } });
    expect(differs(workflow([group(1)]), workflow([group(2)])).changed).toEqual([{ id: 's', title: 'subgraph', settings: ['INSIDE'] }]);
  });

  it('compares links by what they join, and workflow parameters by name', () => {
    const nodes = [node('a'), node('b', { type: 'sort' }), node('c', { type: 'sort' })];
    const then = workflow(nodes, { edges: [link('a', 'b')], parameters: [{ name: 'p', type: 'INT', value: 1 }, { name: 'q', type: 'INT' }] });
    const now = workflow(nodes, {
      edges: [{ ...link('a', 'b'), id: 'another-id' }, link('a', 'c')], parameters: [{ name: 'p', type: 'INT', value: 2 }, { name: 'q', type: 'INT' }],
    });
    expect(differs(then, now)).toMatchObject({ addedLinks: ['BWA-MEM → Samtools sort'], removedLinks: [], parameters: ['p'], changed: [] });
    expect(differs(now, then)).toMatchObject({ addedLinks: [], removedLinks: ['BWA-MEM → Samtools sort'] });
  });

  it('finds nothing between a workflow and itself, whatever the order of its fields', () => {
    const then = workflow([node('a', { params: { threads: 2, ref: 'x' } })]);
    const now = workflow([node('a', { params: { ref: 'x', threads: 2 } })]);
    expect(isSame(differs(then, now))).toBe(true);
  });
});

describe('the comparison', () => {
  beforeEach(async () => { await setLanguage('en'); });
  const now = workflow([node('a', { params: { threads: 4 } }), node('b', { type: 'sort' })], { edges: [link('a', 'b')] });
  const show = (held: Record<string, unknown>, onRestore?: () => void) => render(
    <VersionDiff name="Before the review" time="Dec 26, 2026, 9:00 AM" held={held} workflow={now} objectInfo={catalog} onRestore={onRestore} onClose={() => undefined} />);

  it('stands the version beside the workflow as it is now', () => {
    const onRestore = vi.fn();
    show({ nodes: [node('a'), node('old', { type: 'sort' })], edges: [] }, onRestore);
    const dialog = screen.getByRole('dialog', { name: 'Changes since this version' });
    expect(dialog.querySelector('.version-diff-columns')).toHaveTextContent('Before the reviewDec 26, 2026, 9:00 AMThe workflow now');
    const row = (label: string) => within(dialog).getByText(label).closest('.version-diff-row')!;
    expect(row('Added node').lastElementChild).toHaveTextContent('Samtools sort');
    expect(row('Removed node').firstElementChild).toHaveTextContent('Samtools sort');
    expect(row('Changed node').firstElementChild).toHaveTextContent('BWA-MEM');
    expect(row('Changed node').lastElementChild).toHaveTextContent('Threads');
    expect(row('Added link').lastElementChild).toHaveTextContent('BWA-MEM → Samtools sort');
    expect(dialog.querySelector('.version-diff-summary')).toHaveTextContent('2 added1 removed1 changed');
    within(dialog).getByRole('button', { name: 'Restore this version' }).click();
    expect(onRestore).toHaveBeenCalledOnce();
  });

  it('says so when nothing differs, and offers no restore then, nor to who may not change the workflow', () => {
    const { unmount } = show({ nodes: now.nodes, edges: now.edges }, () => undefined);
    expect(screen.getByText('Nothing has changed since this version.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Restore this version' })).not.toBeInTheDocument();
    unmount();
    show({ nodes: [], edges: [] });
    expect(screen.queryByRole('button', { name: 'Restore this version' })).not.toBeInTheDocument();
  });

  it('is in the active language', async () => {
    await setLanguage('es');
    show({ nodes: [node('a', { position: [5, 5] }), node('b', { type: 'sort' })], edges: [] });
    expect(screen.getByRole('dialog', { name: 'Cambios desde esta versión' })).toBeInTheDocument();
    expect(screen.getByText('El flujo de trabajo ahora')).toBeInTheDocument();
    expect(screen.getByText('Enlace añadido')).toBeInTheDocument();
    expect(screen.queryByText(/versions\./)).not.toBeInTheDocument();
  });
});
