// Convert to subgraph and Unpack subgraph on the canvas: the edit of the whole
// document (utils/subgraph.ts), one undo step, and what the person is told. It
// loads with the first of the two; the document is read once it is there.
import type { TFunction } from 'i18next';
import { toast } from '../../../state/notifications';
import type { ObjectInfo, WorkflowNode } from '../../../types';
import { inputGathers } from '../../../utils/inputLinks';
import { groupSteps, unpackSteps } from '../../../utils/subgraph';
import { getInnerWorkflow, resolveLevel } from '../../../utils/subgraphView';
import { nodeMeta } from '../model/toGraphNode';
import type { Graph } from './useSubgraphView';
import '../../../i18n/locales/en-surfaces/canvas';

export interface RegroupHost {
  root: Graph;
  /** The level the action was asked for on (raw ids). */
  path: string[];
  objectInfo: ObjectInfo;
  emitRoot: (graph: Graph) => void;
  onPushHistory: () => void;
  t: TFunction;
}

/** Whether an input of one of `nodes` keeps several links. */
const gathersAmong = (nodes: readonly WorkflowNode[], objectInfo: ObjectInfo) => (nodeId: string, input: string) => {
  const node = nodes.find(n => n.id === nodeId);
  return inputGathers(node, node && nodeMeta(node, objectInfo), input);
};

const levelNodes = ({ root, path }: RegroupHost) => resolveLevel(root.nodes, root.edges, path)?.nodes ?? [];

/** Wraps the nodes (raw ids of the level) in one subgraph node. */
export function convertSelection(host: RegroupHost, ids: string[]): void {
  const { root, path, objectInfo, emitRoot, onPushHistory, t } = host;
  const made = groupSteps(root, path, ids, t('canvas.subgraphFallbackName'), gathersAmong(levelNodes(host), objectInfo));
  if (!made) return;
  emitRoot(made);
  onPushHistory();
  toast.success(t('canvas.subgraphSelectionConverted'));
}

/** Dissolves the subgraph node `id` (raw id of the level) into its nodes. */
export function unpackSubgraphNode(host: RegroupHost, id: string): void {
  const { root, path, objectInfo, emitRoot, onPushHistory, t } = host;
  const node = levelNodes(host).find(n => n.id === id);
  const out = unpackSteps(root, path, id, gathersAmong((node && getInnerWorkflow(node)?.nodes) ?? [], objectInfo));
  if (!out) {
    toast.warning(t('canvas.subgraphMissingEmbeddedWorkflow'));
    return;
  }
  emitRoot(out);
  onPushHistory();
  const message = [
    ...(out.lostLinks ? [t('canvas.subgraphUnpackedLinksLost', { count: out.lostLinks })] : []),
    ...(out.droppedLinks ? [t('canvas.subgraphUnpackedPortWins', { count: out.droppedLinks })] : []),
  ].join(' ');
  const say = out.lostLinks ? toast.warning : toast.success;
  say(t('canvas.subgraphUnpacked'), message ? { message } : undefined);
}
