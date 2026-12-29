// Why a link is refused, one rule for the three places that need it: React
// Flow's check while a link is drawn (a refused port shows a red ring), the
// message when a link is let go of on a refused port or on a node's body, and
// the dimming of the ports a link cannot reach. Data types are not a reason:
// they are advice, given when the link is made (connectionTypeWarning).
import type { WorkflowEdge } from '../../types';
import { IO_INPUTS_TYPE, viewPrefix } from '../../utils/subgraphView';
import { wouldCreateCycle } from './model/connections';

/**
 * Why a link cannot be made. `subgraph-port` is decided by portFeedingInput
 * below, which needs the inner input's own declaration (whether it gathers):
 * only the canvas hooks have that.
 */
export type Refusal = 'loop' | 'same-direction' | 'self' | 'boundary' | 'subgraph-port';

/**
 * The subgraph port that already feeds this inner input, if one does. The run
 * uses the port's value and ignores a second link there, and unpacking the
 * subgraph used to swap the two silently, so such a link is refused rather
 * than drawn - wherever it would be committed, by a link let go of on the port
 * and by a node picked in Quick Add alike.
 *
 * `gathers`: the input takes several values, and keeps taking both. Null at the
 * workflow's root, where there is no port to feed anything.
 */
export function portFeedingInput(
  edges: readonly WorkflowEdge[], path: string[], nodeId: string, input: string, gathers: boolean,
): string | null {
  if (path.length === 0 || gathers) return null;
  const inputsId = `${viewPrefix(path)}${IO_INPUTS_TYPE}`;
  const fed = edges.find(edge => edge.from.node === inputsId && edge.to.node === nodeId && edge.to.input === input);
  return fed ? fed.from.output : null;
}

/** The two ends of a link being made: the port it was drawn from and the one it reached. */
export interface LinkAttempt {
  fromNode: string;
  /** 'source' is an output, 'target' an input. */
  fromType: 'source' | 'target';
  toNode: string;
  toType: 'source' | 'target';
}

export interface LinkGraph {
  /** Source node id to the ids of the nodes its edges lead to (adjacencyOf). */
  adjacency: ReadonlyMap<string, readonly string[]>;
  /** The boundary panels of the subgraph on screen, if one is. */
  boundary?: { inputs: string; outputs: string };
}

/** The reason a link is refused, or null when it may be made. */
export function explainRefusal(attempt: LinkAttempt, graph: LinkGraph): Refusal | null {
  if (attempt.fromType === attempt.toType) return 'same-direction';
  if (attempt.fromNode === attempt.toNode) return 'self';
  const source = attempt.fromType === 'source' ? attempt.fromNode : attempt.toNode;
  const target = attempt.fromType === 'source' ? attempt.toNode : attempt.fromNode;
  // A subgraph's input panel feeds the nodes inside it; a wire straight to the
  // output panel would make a port that passes a value through untouched.
  if (graph.boundary && source === graph.boundary.inputs && target === graph.boundary.outputs) return 'boundary';
  return wouldCreateCycle(graph.adjacency, source, target) ? 'loop' : null;
}

/** The one toast id every refusal shows under, so a second refusal replaces the first. */
export const REFUSAL_TOAST_ID = 'connection-refused';
