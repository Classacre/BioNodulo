import { afterEach, describe, expect, it, vi } from 'vitest';
import { setCommandContext, type CommandContext } from '../commands/context';
import { frameIfRebuilt } from '../features/workflow/frameReplaced';
import type { Workflow } from '../types';

const workflow = (nodes: Array<[string, number]>) => ({
  id: 'wf', nodes: nodes.map(([id, x]) => ({ id, type: 'x', params: {}, position: [x, 0] })),
}) as unknown as Workflow;

function framed(previous: Workflow, next: Workflow, activeWorkflowId = 'wf') {
  const frameWorkflow = vi.fn();
  setCommandContext({ activeWorkflowId, canvas: { frameWorkflow } } as unknown as CommandContext);
  frameIfRebuilt(previous, next);
  if (frameWorkflow.mock.calls.length > 0) expect(frameWorkflow).toHaveBeenCalledExactlyOnceWith(next.id, previous.nodes);
  return frameWorkflow.mock.calls.length > 0;
}

afterEach(() => setCommandContext(null));

describe('the view after another version of the workflow took the place of the one on screen', () => {
  const mine = workflow([['a', 0], ['b', 100], ['c', 200]]);

  it('stays when most nodes are where they were', () => {
    expect(framed(mine, workflow([['a', 0], ['b', 100], ['c', 900], ['d', 300]]))).toBe(false);
  });

  it('is framed anew when most of it is other nodes, or the same ones elsewhere', () => {
    expect(framed(mine, workflow([['x', 0], ['y', 100], ['c', 200]]))).toBe(true);
    expect(framed(mine, workflow([['a', 5000], ['b', 5100], ['c', 5200]]))).toBe(true);
  });

  it('stays for a workflow that is not on screen, and for an empty one', () => {
    expect(framed(mine, workflow([['x', 0]]), 'another')).toBe(false);
    expect(framed(mine, workflow([]))).toBe(false);
  });
});
