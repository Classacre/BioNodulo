// Brings one node of the open workflow on screen, at whatever level of
// subgraphs it lives: the canvas leaves the level it shows for the node's own,
// waits until the node is drawn there, then selects and frames it. Everything
// that points at a node (an issue's Locate, the run detail's Show node, a run
// message) goes through here, so none of them does nothing while the person
// is inside a subgraph.

import { getDefaultStore } from 'jotai';
import { getCommandContext } from '../../commands/context';
import i18n from '../../i18n';
import { cacheViewport, navStackFor, subgraphNavAtom, type SubgraphNavLevel } from '../../state/subgraphNav';
import type { WorkflowNode } from '../../types';
import { getInnerWorkflow } from '../../utils/subgraphView';

/** A node of the open workflow: its id at its own level and the subgraph nodes that hold it, outermost first. */
export interface NodeLocation {
  nodeId: string;
  path?: readonly string[];
}

/** How many frames a level change may take to draw the node before Locate gives up (about two seconds). */
const MAX_WAIT_FRAMES = 120;

const store = getDefaultStore();

/** The navigation stack down to `path`, or null when the path does not lead to `nodeId`. */
function levelsTo(nodes: readonly WorkflowNode[], path: readonly string[], nodeId: string): SubgraphNavLevel[] | null {
  const levels: SubgraphNavLevel[] = [];
  let current = nodes;
  for (const id of path) {
    const host = current.find(node => node.id === id);
    const inner = host?.type === 'subgraph' ? getInnerWorkflow(host) : null;
    if (!host || !inner) return null;
    levels.push({ nodeId: id, title: host.ui?.title || host.node_info?.display_name || i18n.t('canvas.subgraphFallbackName') });
    current = inner.nodes;
  }
  return current.some(node => node.id === nodeId) ? levels : null;
}

function drawn(viewId: string): boolean {
  return Array.from(document.querySelectorAll<HTMLElement>('.react-flow__node'))
    .some(element => element.dataset.id === viewId && element.getBoundingClientRect().width > 0);
}

/** Resolves once the node is drawn with a size, false when it never is. */
function whenDrawn(viewId: string): Promise<boolean> {
  return new Promise(resolve => {
    let frames = 0;
    const tick = () => {
      if (drawn(viewId)) {
        resolve(true);
        return;
      }
      frames += 1;
      if (frames > MAX_WAIT_FRAMES) resolve(false);
      else requestAnimationFrame(tick);
    };
    tick();
  });
}

/** Selects and frames the node; false when the open workflow has no such node or the canvas is not there. */
export async function locateNode({ nodeId, path = [] }: NodeLocation): Promise<boolean> {
  const ctx = getCommandContext();
  const canvas = ctx?.canvas;
  const owner = ctx?.activeWorkflowId;
  if (!ctx || !canvas || !owner) return false;
  const viewId = [...path, nodeId].join('.');
  const shown = navStackFor(store.get(subgraphNavAtom), owner).map(level => level.nodeId);
  if (shown.length === path.length && shown.every((id, index) => id === path[index])) {
    canvas.focusNode(viewId);
    return true;
  }
  const levels = levelsTo(ctx.services.getActiveWorkflow().nodes, path, nodeId);
  if (!levels) return false;
  // The level being left keeps its camera for when the person comes back, as the breadcrumb does.
  const { x, y, scale } = canvas.getViewport();
  cacheViewport(owner, shown, { x, y, zoom: scale });
  store.set(subgraphNavAtom, { owner, stack: levels });
  if (!await whenDrawn(viewId)) return false;
  // The canvas may have been replaced while it drew the level.
  (getCommandContext()?.canvas ?? canvas).focusNode(viewId);
  return true;
}
