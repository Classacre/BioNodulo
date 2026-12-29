import { describe, expect, it } from 'vitest';
import { roomRule } from '../features/workflow/documents';
import { holdsRow, newestOf, stampedAt, tabHoldsRow } from '../features/workflow/newest';
import type { Workflow, WorkflowEdge, WorkflowNode } from '../types';

const EARLIER = '2026-12-24T08:00:00.000Z';
const LATER = '2026-12-24T09:00:00.000Z';

describe('which of a room and a saved row is newer', () => {
  it.each([
    ['the stamp is at the row\'s revision', LATER, { revision: LATER, content: 'saved' }, 'other', 'room'],
    ['the stamp is later than the row\'s revision', EARLIER, { revision: LATER, content: 'saved' }, 'other', 'room'],
    ['the stamp is older and the room holds exactly the stamped content', LATER, { revision: EARLIER, content: 'saved' }, 'saved', 'row'],
    ['the stamp is older and the room holds something else', LATER, { revision: EARLIER, content: 'saved' }, 'other', 'unknown'],
    ['the stamp is older and nobody says what the room holds', LATER, { revision: EARLIER, content: 'saved' }, undefined, 'unknown'],
    ['the stamp is older and names no content', LATER, { revision: EARLIER }, undefined, 'unknown'],
    ['the room has no stamp', LATER, null, 'saved', 'unknown'],
    ['the row has no revision', undefined, { revision: LATER, content: 'saved' }, 'saved', 'unknown'],
    ['the stamp\'s revision cannot be read', LATER, { revision: 'yesterday', content: 'saved' }, 'saved', 'unknown'],
    ['the row\'s revision cannot be read', 'yesterday', { revision: LATER, content: 'saved' }, 'saved', 'unknown'],
  ] as const)('%s: %s', (_case, revision, stamp, roomContent, newest) => {
    expect(newestOf(revision, stamp, roomContent)).toBe(newest);
  });

  it('takes one instant written with and without milliseconds, or in another zone, for the same revision', () => {
    expect(newestOf('2026-12-24T09:00:00Z', { revision: LATER })).toBe('room');
    expect(newestOf(LATER, { revision: '2026-12-24T09:00:00Z' })).toBe('room');
    expect(newestOf(LATER, { revision: '2026-12-24T10:00:00+01:00' })).toBe('room');
  });

  it('is what the save queue asks, once this file is loaded', () => {
    expect(roomRule.current).toEqual({ newestOf, stampedAt, tabHoldsRow });
  });

  it('takes a stamp for the save a row holds only when the two are the same moment', () => {
    expect(stampedAt(LATER, LATER)).toBe(true);
    expect(stampedAt('2026-12-24T09:00:00Z', LATER)).toBe(true);
    expect(stampedAt(EARLIER, LATER)).toBe(false);
    // A row that was just read is never older than a stamp that is true.
    expect(stampedAt(LATER, EARLIER)).toBe(false);
    expect(stampedAt(undefined, LATER)).toBe(false);
    expect(stampedAt(LATER, undefined)).toBe(false);
    expect(stampedAt('yesterday', 'yesterday')).toBe(false);
  });
});

function node(id: string, v = '1'): WorkflowNode {
  return { id, type: 'fastqc', position: [0, 0], params: { v } };
}

function link(from: string, to: string, more: Partial<WorkflowEdge> = {}): WorkflowEdge {
  return { id: `${from}-${to}`, from: { node: from, output: 'out' }, to: { node: to, input: 'in' }, ...more };
}

function workflow(nodes: WorkflowNode[], more: Partial<Workflow> = {}): Workflow {
  return { id: '', version: '2.0', app: 'bionodulo', name: 'Team workflow', description: '', nodes, edges: [], outputs: {}, parameters: [], ...more };
}

describe('whether a tab holds everything a row changed since the tab\'s last save', () => {
  const base = workflow([node('a'), node('b')]);

  it('holds a row that did not change, whatever the tab changed, added or deleted', () => {
    expect(holdsRow(base, workflow([node('a', 'mine'), node('c')]), base)).toBe(true);
  });

  it('holds a row whose changed, added and deleted entries are the tab\'s own', () => {
    const mine = workflow([node('a', 'theirs'), node('c'), node('d', 'mine')]);
    expect(holdsRow(base, mine, workflow([node('a', 'theirs'), node('c')]))).toBe(true);
  });

  it('holds a row that has only a part of what the tab changed', () => {
    const mine = workflow([node('a', 'theirs'), node('b', 'mine')]);
    expect(holdsRow(base, mine, workflow([node('a', 'theirs'), node('b')]))).toBe(true);
  });

  it.each([
    ['changed an entry the tab holds as it was', workflow([node('a', 'theirs'), node('b')])],
    ['added an entry the tab lacks', workflow([node('a'), node('b'), node('c')])],
    ['deleted an entry the tab still holds', workflow([node('a')])],
  ])('does not hold a row that %s', (_case, row) => {
    expect(holdsRow(base, workflow([node('a'), node('b', 'mine')]), row)).toBe(false);
  });

  it('does not hold a row that changed an entry to another value than the tab did', () => {
    expect(holdsRow(base, workflow([node('a', 'mine'), node('b')]), workflow([node('a', 'theirs'), node('b')]))).toBe(false);
  });

  it('does not hold a row that keeps an entry changed which the tab deleted', () => {
    expect(holdsRow(base, workflow([node('b')]), workflow([node('a', 'theirs'), node('b')]))).toBe(false);
  });

  it('reads the name, the description and the parameters the same way', () => {
    const renamed = { ...base, name: 'Renamed elsewhere' };
    expect(holdsRow(base, workflow([node('a', 'mine'), node('b')]), renamed)).toBe(false);
    expect(holdsRow(base, { ...base, name: 'Renamed elsewhere' }, renamed)).toBe(true);
    expect(holdsRow(base, base, { ...base, description: 'Described elsewhere' })).toBe(false);
    const parameters = [{ name: 'threads', type: 'number', value: 4 }] as Workflow['parameters'];
    expect(holdsRow(base, base, { ...base, parameters })).toBe(false);
    expect(holdsRow(base, { ...base, parameters }, { ...base, parameters })).toBe(true);
  });

  it('reads comments by their id', () => {
    const comment = { id: 'c1', text: 'Why 4?', author: 'ann', createdAt: EARLIER } as unknown as NonNullable<Workflow['comments']>[number];
    expect(holdsRow(base, base, { ...base, comments: [comment] })).toBe(false);
    expect(holdsRow(base, { ...base, comments: [comment] }, { ...base, comments: [comment] })).toBe(true);
    expect(holdsRow({ ...base, comments: [comment] }, { ...base, comments: [comment] }, base)).toBe(false);
  });

  it('is not asked of a tab at a revision from before the stamp it knows', () => {
    const mine = workflow([node('a', 'mine'), node('b')]);
    expect(tabHoldsRow(null, EARLIER, base, mine, base)).toBe(true);
    expect(tabHoldsRow({ revision: EARLIER }, EARLIER, base, mine, base)).toBe(true);
    expect(tabHoldsRow({ revision: EARLIER }, LATER, base, mine, base)).toBe(true);
    expect(tabHoldsRow({ revision: LATER }, EARLIER, base, mine, base)).toBe(false);
    expect(tabHoldsRow({ revision: LATER }, undefined, base, mine, base)).toBe(false);
    expect(tabHoldsRow(null, EARLIER, base, mine, workflow([node('a'), node('b', 'theirs')]))).toBe(false);
  });

  describe('links into one input', () => {
    const nodes = [node('a'), node('b'), node('merge')];
    const first = link('a', 'merge');
    const second = link('b', 'merge');

    it('takes a row saved before links had places for the same as a tab that gave them places', () => {
      const row = workflow(nodes, { edges: [first, second] });
      const mine = workflow(nodes, { edges: [{ ...first, order: 0 }, { ...second, order: 1 }] });
      expect(holdsRow(row, mine, row)).toBe(true);
      expect(holdsRow(mine, mine, row)).toBe(true);
    });

    it('takes other numbers for the same order for the same', () => {
      const row = workflow(nodes, { edges: [{ ...first, order: 3 }, { ...second, order: 7 }] });
      const mine = workflow(nodes, { edges: [{ ...first, order: 0 }, { ...second, order: 1 }] });
      expect(holdsRow(mine, mine, row)).toBe(true);
    });

    it('does not hold a row in which the order was changed elsewhere', () => {
      const mine = workflow(nodes, { edges: [{ ...first, order: 0 }, { ...second, order: 1 }] });
      const row = workflow(nodes, { edges: [{ ...first, order: 1 }, { ...second, order: 0 }] });
      expect(holdsRow(mine, mine, row)).toBe(false);
      expect(holdsRow(mine, row, row)).toBe(true);
    });

    it('does not hold a row with a link the tab lacks, and holds one without a link the tab drew', () => {
      const one = workflow(nodes, { edges: [first] });
      const both = workflow(nodes, { edges: [first, second] });
      expect(holdsRow(one, one, both)).toBe(false);
      expect(holdsRow(one, both, one)).toBe(true);
    });
  });
});
