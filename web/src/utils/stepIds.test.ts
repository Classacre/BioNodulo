import { describe, expect, it } from 'vitest';
import type { WorkflowNode } from '../types';
import { findStep, idFromPlace, renameFolders, renameListed, withOwnIds } from './stepIds';

const node = (id: string, params: Record<string, unknown> = {}, type = 'tool'): WorkflowNode => ({ id, type, position: [0, 0], params });
const sub = (id: string, nodes: WorkflowNode[]) => node(id, { workflow: { nodes, edges: [] }, input_ports: [], output_ports: [] }, 'subgraph');

describe('the step a comment names', () => {
  const found = (nodes: WorkflowNode[], named: string) => {
    const step = findStep(nodes, named);
    return step && [...step.path, step.node.id].join('/');
  };

  it('is the one at that place, also when an id holds a dot', () => {
    expect(found([node('a'), sub('g', [node('a')])], 'a')).toBe('a');
    expect(found([node('a'), sub('g', [node('a')])], 'g.a')).toBe('g/a');
    expect(found([node('g'), node('g.a')], 'g.a')).toBe('g.a');
    expect(found([sub('g.1', [node('a.b')])], 'g.1.a.b')).toBe('g.1/a.b');
  });

  it('is found after it went into a group, came out of one, or changed the group', () => {
    expect(found([sub('g', [node('a')])], 'a')).toBe('g/a');
    expect(found([sub('g', [sub('h', [node('a')])])], 'g.a')).toBe('g/h/a');
    expect(found([node('a')], 'g.h.a')).toBe('a');
    expect(found([sub('other', [node('a')])], 'g.a')).toBe('other/a');
  });

  it('is told from a step that has its id elsewhere, as in files with old copies', () => {
    const copies = [sub('g', [node('a')]), sub('h', [node('a')])];
    expect(found(copies, 'h.a')).toBe('h/a');
    expect(found([sub('g', [node('a')]), sub('h', [sub('new', [node('a')])])], 'h.a')).toBe('h/new/a');
    // Unpacked beside the other one, it got another id.
    expect(found([node('a'), node(idFromPlace('tool', 'h.a'))], 'h.a')).toBe(idFromPlace('tool', 'h.a'));
  });

  it('is none when the step is gone', () => {
    expect(found([node('b'), sub('g', [node('ba')])], 'g.a')).toBeNull();
    expect(found([], 'a')).toBeNull();
  });
});

describe('what names a step', () => {
  it('a list keeps its spaces and the names it does not know', () => {
    const ids = new Map([['a', 'x'], ['b c', 'y']]);
    const listed = (value: unknown) => renameListed(node('r', { only_retry_specific_nodes: value }, 'retry'), ids).params.only_retry_specific_nodes;
    expect(listed(' a ,b c,  d,ab')).toBe(' x ,y,  d,ab');
    expect(listed(['a', 'd'])).toEqual(['x', 'd']);
    const other = node('t', { only_retry_specific_nodes: 'a' });
    expect(renameListed(other, ids)).toBe(other);
  });

  it('a folder is renamed as far as it is known, only in Filter Rows over that column, and a level without one stays the same object', () => {
    const folders = new Map([['e1', 's1'], ['e1/loop', 's1/loop_2']]);
    const filter = (value: string, column = 'subgraph') => node('f', { column, value }, 'filter_rows');
    const value = (step: WorkflowNode) => renameFolders([sub('g', [step])], folders)[0].params.workflow as { nodes: WorkflowNode[] };
    expect(value(filter('e1/loop/')).nodes[0].params.value).toBe('s1/loop_2/');
    expect(value(filter('e1/other/')).nodes[0].params.value).toBe('s1/other/');
    for (const same of [filter('e10/loop/'), filter('e1/loop/', 'name'), filter('E1 up')]) {
      const nodes = [sub('g', [same])];
      expect(renameFolders(nodes, folders)).toBe(nodes);
    }
  });
});

describe('a copy', () => {
  it('has new ids on its level; deeper a step keeps its id where the workflow has none of that id', () => {
    const taken = new Set(['a', 'g']);
    const { nodes, ids } = withOwnIds({ nodes: [node('b'), sub('g', [node('A'), node('b'), node('c')])], edges: [] }, taken);
    expect(nodes.map(found => found.id)).toEqual([ids.get('b'), ids.get('g')]);
    expect(ids.get('b')).toMatch(/^tool_[0-9a-f]{8}$/);
    const inner = (nodes[1].params.workflow as { nodes: WorkflowNode[] }).nodes.map(found => found.id);
    expect(inner[0]).toMatch(/^tool_[0-9a-f]{8}$/);
    expect(inner.slice(1)).toEqual(['b', 'c']);
    expect([...inner, ...ids.values()].every(id => taken.has(id.toLowerCase()))).toBe(true);
  });

  it('of a step that runs another workflow leaves that workflow alone', () => {
    const other = node('w', { workflow: { nodes: [node('a')], edges: [] } }, 'sub_workflow');
    expect(withOwnIds({ nodes: [other], edges: [] }, new Set(['a'])).nodes[0].params).toEqual(other.params);
  });
});
