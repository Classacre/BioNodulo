// The message about an input that gathers values getting its second link. Two
// samples then become a list for the tool instead of one replacing the other,
// so the person is told, and can keep only the new link.
import type { TFunction } from 'i18next';
import { dismissNotification, toast } from '../../../state/notifications';
import type { ObjectInfo, WorkflowEdge } from '../../../types';
import { sameInput, sameLink } from '../../../utils/inputLinks';
import { paramLabel } from '../../../utils/paramLabels';
import { inputPanelEdgeId, isBoundaryEdgeId, viewPrefix } from '../../../utils/subgraphView';
import { nodeMeta } from '../model/toGraphNode';
import type { SubgraphView } from './useSubgraphView';

/** The toast that says what a new link did to the other links of its input: the next link's takes its place. */
export const REPLACED_TOAST_ID = 'connection-replaced';

interface LinkHost extends Pick<SubgraphView, 'refs' | 'emitEdges'> {
  objectInfo: ObjectInfo;
  onPushHistory: () => void;
  t: TFunction;
}

/**
 * `made` is a link just made into an input that gathers, and `edges` the links
 * of the level with it. A link of the Subgraph Inputs panel is a port of the
 * subgraph node, which "Keep only the new one" could not take away: with one
 * on either side the message offers nothing.
 */
export function noteSecondLink({ refs, emitEdges, objectInfo, onPushHistory, t }: LinkHost, made: WorkflowEdge, edges: readonly WorkflowEdge[]): void {
  const others = edges.filter(edge => edge.id !== made.id && sameInput(edge, made));
  if (others.length !== 1) {
    if (others.length) dismissNotification(REPLACED_TOAST_ID);
    return;
  }
  const node = refs.nodes.current.find(candidate => candidate.id === made.to.node);
  const types = node && nodeMeta(node, objectInfo)?.input_types;
  const input = paramLabel(made.to.input, types?.required?.[made.to.input] ?? types?.optional?.[made.to.input]);
  const prefix = viewPrefix(refs.path.current);
  const keepNew = () => {
    const current = refs.edges.current;
    const now = current.find(edge => edge.id === made.id);
    // Changed since, by an edit or an undo: it is not this link any more.
    if (!now || !sameLink(now, made)) return;
    emitEdges(current.filter(edge => edge === now || !sameInput(edge, made)));
    onPushHistory();
  };
  toast.info(t('canvas.connection.secondLink', { input }), {
    id: REPLACED_TOAST_ID,
    actions: [made, ...others].some(edge => isBoundaryEdgeId(edge.id, prefix)) ? []
      : [{ label: t('canvas.connection.keepOnlyNew'), onClick: keepNew, dismiss: true }],
  });
}

/** The same for a link just drawn from the Subgraph Inputs panel: from its `port`, or from its "+" (null), which makes one. */
export function noteSecondPanelLink(host: LinkHost, port: string | null, to: WorkflowEdge['to']): void {
  const path = host.refs.path.current;
  const edges = host.refs.edges.current;
  const made: WorkflowEdge = { id: inputPanelEdgeId(viewPrefix(path), port ?? ''), from: { node: '', output: '' }, to };
  // The port led there already.
  if (edges.some(edge => edge.id === made.id && sameInput(edge, made))) return;
  noteSecondLink(host, made, edges);
}
