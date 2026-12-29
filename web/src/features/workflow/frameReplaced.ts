// The camera after another version of a workflow took a tab's place under the
// same id. A version that is much the same keeps the view the person had; one
// that is mostly other nodes, or the same ones elsewhere, is framed anew, or
// the view would rest on an empty place.

import { getCommandContext } from '../../commands/context';
import type { Workflow } from '../../types';

/** The share of the new version's nodes that has to be where it was for the view to stay. */
const FAMILIAR_SHARE = 0.5;

/** Whether less than half of `next` is where it was in `previous`. */
export function isRebuilt(previous: Pick<Workflow, 'nodes'>, next: Pick<Workflow, 'nodes'>): boolean {
  if (next.nodes.length === 0) return false;
  const places = new Map(previous.nodes.map(node => [node.id, node.position]));
  const stayed = next.nodes.filter(node => {
    const place = places.get(node.id);
    return place && place[0] === node.position[0] && place[1] === node.position[1];
  });
  return stayed.length < next.nodes.length * FAMILIAR_SHARE;
}

/** Frames `next` when it is the workflow on screen and is rebuilt; the canvas may show it already. */
export function frameIfRebuilt(previous: Workflow, next: Workflow): void {
  const ctx = getCommandContext();
  if (next.id && ctx?.activeWorkflowId === next.id && isRebuilt(previous, next)) ctx.canvas?.frameWorkflow(next.id, previous.nodes);
}
