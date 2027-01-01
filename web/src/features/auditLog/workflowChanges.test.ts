import { describe, expect, it } from 'vitest';
import cases from './workflowChanges.cases.json';
import { workflowChanges } from './workflowChanges';

describe('workflowChanges', () => {
  // The same table as at the website: one rule, one case.
  it.each(cases)('$name', ({ before, after, changes }) => {
    expect(workflowChanges(before, after)).toEqual(changes);
  });

  it('names no value of a setting anywhere in its answer', () => {
    const holding = (value: string) => ({
      name: 'w', edges: [],
      nodes: [{ id: 'a', type: 'x', params: { token: value, nested: { key: value } }, ui: { color: value }, meta: { note: value } }],
      parameters: [{ name: 'p', value }], environment: { variables: { KEY: value } },
    });
    const changes = JSON.stringify(workflowChanges(holding('hunter2-old'), holding('hunter2-new')));
    expect(changes).toContain('token');
    expect(changes).not.toContain('hunter2');
  });

  it('tells a setting that is missing, or undefined as in an open tab, from one that is null', () => {
    const holding = (params: Record<string, unknown>) => ({ nodes: [{ id: 'a', type: 'x', params }], edges: [] });
    expect(workflowChanges(holding({}), holding({ p: undefined }))).toBeNull();
    expect(workflowChanges(holding({ p: undefined }), holding({ p: null }))?.changed[0].params).toEqual(['p']);
  });

  it('does not throw on a document nested deeper than the stack goes', () => {
    let deep: unknown = 1;
    for (let level = 0; level < 200_000; level += 1) deep = [deep];
    const holding = (value: unknown) => ({ nodes: [{ id: 'a', type: 'x', params: { value } }], edges: [] });
    expect(workflowChanges(holding(deep), holding([deep]))).toMatchObject({ other: true });
  });
});
