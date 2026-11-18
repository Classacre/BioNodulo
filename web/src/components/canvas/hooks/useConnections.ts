// Making, checking and moving links. Inside a subgraph, a link that touches a
// boundary panel edits the host node's ports instead of adding an edge. A link
// let go of on a node's body goes to the first free port of that node that
// fits it; one let go of in empty canvas opens Quick Add for it.
import { useCallback, useMemo, useRef } from 'react';
import type { Connection, FinalConnectionState, Edge as RFEdge } from '@xyflow/react';
import { useTranslation } from 'react-i18next';
import { choosePort, portsOfNode, type PortDirection } from '../../../features/canvasInput/connectNewNode';
import { isEmptyCanvasTarget, openQuickAdd } from '../../../features/canvasInput/quickAdd';
import { toast } from '../../../state/notifications';
import type { ObjectInfo, WorkflowEdge } from '../../../types';
import { ADD_PORT_HANDLE, IO_INPUTS_TYPE, IO_OUTPUTS_TYPE, isIOPanelNode, isIOPanelNodeId, viewPrefix, wirePort } from '../../../utils/subgraphView';
import type { FlowPoint } from '../canvasModel';
import { adjacencyOf, connectionTypeWarning, wouldCreateCycle } from '../model/connections';
import { nodeMeta } from '../model/toGraphNode';
import type { SubgraphView } from './useSubgraphView';

interface ConnectionsInput {
  view: SubgraphView;
  objectInfo: ObjectInfo;
  outTypeByNodeOutput: ReadonlyMap<string, string>;
  inTypeByNodeInput: ReadonlyMap<string, string>;
  screenToFlow: (point: { x: number; y: number }) => FlowPoint;
  onPushHistory: () => void;
}

/** Where a mouse or touch gesture ended, in screen coordinates. */
function pointerOf(event: MouseEvent | TouchEvent): { x: number; y: number } | null {
  if ('changedTouches' in event) {
    const touch = event.changedTouches[0];
    return touch ? { x: touch.clientX, y: touch.clientY } : null;
  }
  return { x: event.clientX, y: event.clientY };
}

export function useConnections({ view, objectInfo, outTypeByNodeOutput, inTypeByNodeInput, screenToFlow, onPushHistory }: ConnectionsInput) {
  const { t } = useTranslation();
  const { edges: viewEdges, refs, emitEdges, emitRoot } = view;

  const onConnect = useCallback((connection: Connection) => {
    if (!connection.source || !connection.target || !connection.sourceHandle || !connection.targetHandle) return;
    if (connection.source === connection.target) return;

    // Boundary wiring inside a subgraph: a connection touching an IO panel
    // edits the host's params.input_ports / params.output_ports (the engine
    // contract) instead of adding an edge. The visible wire is derived from
    // the port entry, so it appears on its own after the write-back.
    const path = refs.path.current;
    const root = refs.root.current;
    if (path.length > 0) {
      const prefix = viewPrefix(path);
      const inputsId = `${prefix}${IO_INPUTS_TYPE}`;
      const outputsId = `${prefix}${IO_OUTPUTS_TYPE}`;
      if (connection.source === inputsId) {
        if (connection.target === outputsId) return;
        const innerNode = connection.target.slice(prefix.length);
        const portType = connection.sourceHandle === ADD_PORT_HANDLE
          ? (inTypeByNodeInput.get(`${connection.target}:${connection.targetHandle}`) || '*')
          : (outTypeByNodeOutput.get(`${connection.source}:${connection.sourceHandle}`) || '*');
        emitRoot(wirePort(
          root.nodes, root.edges, path, 'input',
          connection.sourceHandle === ADD_PORT_HANDLE ? null : connection.sourceHandle,
          innerNode, connection.targetHandle, portType,
        ));
        onPushHistory();
        return;
      }
      if (connection.target === outputsId) {
        if (connection.source === inputsId) return;
        const innerNode = connection.source.slice(prefix.length);
        const portType = connection.targetHandle === ADD_PORT_HANDLE
          ? (outTypeByNodeOutput.get(`${connection.source}:${connection.sourceHandle}`) || '*')
          : (inTypeByNodeInput.get(`${connection.target}:${connection.targetHandle}`) || '*');
        emitRoot(wirePort(
          root.nodes, root.edges, path, 'output',
          connection.targetHandle === ADD_PORT_HANDLE ? null : connection.targetHandle,
          innerNode, connection.sourceHandle, portType,
        ));
        onPushHistory();
        return;
      }
      // Boundary edges themselves are not reconnectable, so a connection
      // landing on a panel handle can only come from the cases above.
      if (connection.source === outputsId || connection.target === inputsId) return;
    }

    const newEdge: WorkflowEdge = {
      id: `e_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`,
      from: { node: connection.source, output: connection.sourceHandle },
      to: { node: connection.target, input: connection.targetHandle },
    };
    // One connection per input slot: drop any edge already in that slot.
    const filtered = refs.edges.current.filter(e => !(e.to.node === connection.target && e.to.input === connection.targetHandle));
    emitEdges([...filtered, newEdge]);
    onPushHistory();

    // The link is made either way. If our type model disagrees with it, say so
    // rather than refusing: the model is sometimes wrong, and the tool itself
    // gives the authoritative answer when the workflow runs.
    const outType = outTypeByNodeOutput.get(`${connection.source}:${connection.sourceHandle}`) || '';
    const inType = inTypeByNodeInput.get(`${connection.target}:${connection.targetHandle}`) || '';
    const warning = connectionTypeWarning(outType, inType, {
      source: connection.sourceHandle,
      target: connection.targetHandle,
    });
    if (warning) {
      toast.warning(t('canvas.connection.typeMismatch'), {
        message: warning,
        actions: [
          {
            label: t('common.undo'),
            onClick: () => {
              emitEdges(refs.edges.current.filter(e => e.id !== newEdge.id));
              onPushHistory();
            },
          },
        ],
      });
    }
  }, [refs, emitEdges, emitRoot, onPushHistory, outTypeByNodeOutput, inTypeByNodeInput, t]);

  // Native connection gate: React Flow calls this while the user drags a link
  // and greys out the ports it rejects. Self-links and cycles are rejected;
  // types are advisory, not a gate. Our own type model is not always right --
  // FastQC's report directory is exactly what MultiQC consumes, yet the
  // declared types disagreed -- so a mismatch is reported on drop instead (see
  // onConnect). The adjacency is memoized on edges so a connection drag does
  // not rebuild the graph for every hovered port.
  const adjacency = useMemo(() => adjacencyOf(viewEdges), [viewEdges]);
  const isValidConnection = useCallback((conn: Connection | RFEdge): boolean => {
    const { source, target } = conn;
    if (!source || !target || source === target) return false;
    return !wouldCreateCycle(adjacency, source, target);
  }, [adjacency]);

  // Native edge reconnection: drag an existing edge's end onto another port.
  // The ref tracks whether a drag actually landed on a valid handle — if it's
  // dropped on empty canvas, onReconnectEnd deletes the edge (React Flow's
  // "reconnect to nowhere = remove" pattern).
  const edgeReconnectSuccessful = useRef(true);
  // A link end being moved also ends in onConnectEnd, before onReconnectEnd.
  const reconnecting = useRef(false);
  const onReconnectStart = useCallback(() => {
    edgeReconnectSuccessful.current = false;
    reconnecting.current = true;
  }, []);
  const onReconnect = useCallback((oldEdge: RFEdge, newConn: Connection) => {
    if (!newConn.source || !newConn.target || !newConn.sourceHandle || !newConn.targetHandle) return;
    edgeReconnectSuccessful.current = true;
    const filtered = refs.edges.current.filter(e =>
      e.id !== oldEdge.id && !(e.to.node === newConn.target && e.to.input === newConn.targetHandle));
    filtered.push({
      id: oldEdge.id,
      from: { node: newConn.source, output: newConn.sourceHandle },
      to: { node: newConn.target, input: newConn.targetHandle },
    });
    emitEdges(filtered);
    onPushHistory();
  }, [refs, emitEdges, onPushHistory]);
  const onReconnectEnd = useCallback((_evt: unknown, edge: RFEdge) => {
    if (!edgeReconnectSuccessful.current) {
      emitEdges(refs.edges.current.filter(e => e.id !== edge.id));
      onPushHistory();
    }
    edgeReconnectSuccessful.current = true;
    reconnecting.current = false;
  }, [refs, emitEdges, onPushHistory]);

  // A new link that did not reach a port. Links of a subgraph's boundary
  // panels keep to their ports: those edit the host node's port list.
  const onConnectEnd = useCallback((event: MouseEvent | TouchEvent, state: FinalConnectionState) => {
    if (reconnecting.current || state.isValid || state.toHandle) return;
    const { fromNode, fromHandle } = state;
    if (!fromNode || !fromHandle?.id || fromHandle.id === ADD_PORT_HANDLE) return;
    if (isIOPanelNodeId(fromNode.id, viewPrefix(refs.path.current))) return;
    const point = pointerOf(event);
    if (!point) return;
    const fromOutput = fromHandle.type === 'source';
    const key = `${fromNode.id}:${fromHandle.id}`;
    const dataType = (fromOutput ? outTypeByNodeOutput.get(key) : inTypeByNodeInput.get(key)) ?? '';
    const hit = document.elementFromPoint(point.x, point.y);
    const nodeElement = hit?.closest<HTMLElement>('.react-flow__node');
    if (nodeElement && !nodeElement.classList.contains('react-flow__node-group')) {
      const targetId = nodeElement.dataset.id;
      const target = refs.nodes.current.find(n => n.id === targetId);
      if (!target || target.id === fromNode.id || isIOPanelNode(target)) return;
      const direction: PortDirection = fromOutput ? 'input' : 'output';
      const ports = portsOfNode(target, nodeMeta(target, objectInfo), direction);
      const taken = new Set(fromOutput
        ? refs.edges.current.filter(e => e.to.node === target.id).map(e => e.to.input)
        : []);
      const port = choosePort(ports, direction, dataType, taken);
      if (!port) {
        const title = target.ui?.title || nodeMeta(target, objectInfo)?.display_name || target.type;
        const fits = choosePort(ports, direction, dataType) !== null;
        toast.warning(t(!fromOutput ? 'quickAdd.noOutputOnNode' : fits ? 'quickAdd.noFreeInputOnNode' : 'quickAdd.noInputOnNode', {
          title, type: dataType || '*',
        }));
        return;
      }
      const connection: Connection = fromOutput
        ? { source: fromNode.id, sourceHandle: fromHandle.id, target: target.id, targetHandle: port.name }
        : { source: target.id, sourceHandle: port.name, target: fromNode.id, targetHandle: fromHandle.id };
      if (isValidConnection(connection)) onConnect(connection);
      return;
    }
    if (!isEmptyCanvasTarget(hit)) return;
    openQuickAdd({
      screen: point,
      flow: screenToFlow(point),
      pending: { nodeId: fromNode.id, handleId: fromHandle.id, handleType: fromOutput ? 'source' : 'target', dataType },
    });
  }, [refs, objectInfo, outTypeByNodeOutput, inTypeByNodeInput, screenToFlow, isValidConnection, onConnect, t]);

  return { onConnect, onConnectEnd, isValidConnection, onReconnectStart, onReconnect, onReconnectEnd };
}
