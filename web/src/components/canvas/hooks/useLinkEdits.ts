// What the menus and the inspector do with a link that is there already:
// remove it, split it with a reroute, and put the links into one input that
// gathers values in another order. Drawing and moving links is in
// useConnections.
import { useMemo } from 'react';
import { newNodeId } from '../../../features/canvasInput/createNode';
import type { WorkflowEdge, WorkflowNode } from '../../../types';
import { hasPlace, sameInput } from '../../../utils/inputLinks';
import { boundaryEdgePort, isBoundaryEdgeId, unwirePort, viewPrefix } from '../../../utils/subgraphView';
import type { CanvasActions, FlowPoint } from '../canvasModel';
import type { SubgraphView } from './useSubgraphView';

export type LinkEdits = Pick<CanvasActions, 'removeEdge' | 'orderLinks' | 'insertReroute' | 'addReroute'>;

export function useLinkEdits(view: SubgraphView, onPushHistory: () => void): LinkEdits {
  const { refs, emitView, emitNodes, emitEdges, emitRoot } = view;
  return useMemo<LinkEdits>(() => {
    const nodes = () => refs.nodes.current;
    const edges = () => refs.edges.current;
    // A reroute is a bare pass-through dot placed at a flow point.
    const reroute = (at: FlowPoint): WorkflowNode => ({
      id: `${viewPrefix(refs.path.current)}${newNodeId('reroute')}`, type: 'reroute', params: {}, position: [at.x, at.y], ui: { title: '' },
    });
    return {
      // A subgraph boundary link is a port of the host subgraph node, so
      // removing it removes the port (and the parent level's wires to it).
      removeEdge: (edgeId) => {
        const path = refs.path.current;
        const boundary = boundaryEdgePort(edgeId, viewPrefix(path));
        if (boundary) {
          const root = refs.root.current;
          emitRoot(unwirePort(root.nodes, root.edges, path, boundary.direction, boundary.portName));
        } else {
          emitEdges(edges().filter(e => e.id !== edgeId));
        }
        onPushHistory();
      },
      // Every link of the input gets a new place, above the ones they have: in
      // a shared session all of them are written then, also one whose place
      // only this tab knew. The list follows when the edit is handed up.
      orderLinks: (edgeIds) => {
        const first = edges().find(e => edgeIds.includes(e.id));
        if (!first) return;
        const prefix = viewPrefix(refs.path.current);
        const links = edges().filter(e => sameInput(e, first) && !isBoundaryEdgeId(e.id, prefix));
        const asked = edgeIds.map(id => links.find(e => e.id === id)).filter((e): e is WorkflowEdge => e !== undefined);
        // A link that came in since the order was asked for stays behind the others.
        const wanted = [...asked, ...links.filter(e => !asked.includes(e))];
        if (wanted.every((link, index) => link === links[index])) return;
        const above = Math.max(-1, ...links.filter(hasPlace).map(link => link.order)) + 1;
        const placed = new Map(wanted.map((link, index) => [link.id, { ...link, order: above + index }]));
        emitEdges(edges().map(e => placed.get(e.id) ?? e));
        onPushHistory();
      },
      // The link's second half takes its place among the links into its input.
      insertReroute: (edgeId, at) => {
        const edge = edges().find(e => e.id === edgeId);
        if (!edge) return;
        const node = reroute(at);
        const into: WorkflowEdge = { id: `${edge.from.node}:${edge.from.output}->${node.id}:input`, from: edge.from, to: { node: node.id, input: 'input' } };
        const onward: WorkflowEdge = { ...edge, id: `${node.id}:output->${edge.to.node}:${edge.to.input}`, from: { node: node.id, output: 'output' } };
        emitView(nodes().concat(node), edges().flatMap(e => (e.id === edgeId ? [into, onward] : [e])));
        onPushHistory();
      },
      addReroute: (at) => {
        emitNodes([...nodes(), reroute(at)]);
        onPushHistory();
      },
    };
  }, [refs, emitView, emitNodes, emitEdges, emitRoot, onPushHistory]);
}
