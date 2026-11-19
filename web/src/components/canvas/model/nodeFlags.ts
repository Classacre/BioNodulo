// The on/off flags of a node the canvas toggles. Mute and bypass are read by
// the engine from `ui` (where the editor writes them) and from `meta` (where
// saved templates carry them), so a node is muted or bypassed when either
// says so, and switching one off clears both.
import type { WorkflowNode } from '../../../types';

export type NodeFlag = 'muted' | 'bypassed' | 'pinned' | 'output';

type TemplateMeta = Record<string, unknown>;

function templateMeta(node: WorkflowNode): TemplateMeta | undefined {
  const meta = (node as { meta?: unknown }).meta;
  return meta && typeof meta === 'object' ? meta as TemplateMeta : undefined;
}

export function isFlagOn(node: WorkflowNode, flag: NodeFlag): boolean {
  if (node.ui?.[flag]) return true;
  return (flag === 'muted' || flag === 'bypassed') && Boolean(templateMeta(node)?.[flag]);
}

/**
 * The node with `flag` set to `on`. Mute and bypass exclude each other: a node
 * either passes its data on or stops the branch, so turning one on turns the
 * other off.
 */
export function withFlag(node: WorkflowNode, flag: NodeFlag, on: boolean): WorkflowNode {
  const ui = { ...node.ui, [flag]: on };
  let next: WorkflowNode = { ...node, ui };
  const cleared: NodeFlag[] = [];
  if (!on && (flag === 'muted' || flag === 'bypassed')) cleared.push(flag);
  if (on && flag === 'muted') { ui.bypassed = false; cleared.push('bypassed'); }
  if (on && flag === 'bypassed') { ui.muted = false; cleared.push('muted'); }
  const meta = templateMeta(node);
  if (meta && cleared.some(name => meta[name])) {
    const rest = { ...meta };
    for (const name of cleared) delete rest[name];
    next = { ...next, meta: rest } as WorkflowNode;
  }
  return next;
}
