// Making, checking and moving links. Inside a subgraph, a link that touches a
// boundary panel edits the host node's ports instead of adding an edge. A link
// let go of on a node's body goes to the first free port of that node that
// fits it; one let go of in empty canvas opens Quick Add for it. Both hold for
// a link drawn from a boundary panel's port or its '+' too. A link that
// is refused, on a port or on a node's body, says why (connectionRules). A new
// link takes an input over, and a message says which link it replaced, with
// Undo; an input made to gather values keeps all its links, in the order they
// were drawn (utils/inputLinks.ts), and a message comes with the second one.
import { useCallback, useMemo, useRef } from 'react';
import type { Connection, FinalConnectionState, Edge as RFEdge } from '@xyflow/react';
import type { TFunction } from 'i18next';
import { useTranslation } from 'react-i18next';
import { choosePort, portsOfNode, type PortDirection } from '../../../features/canvasInput/connectNewNode';
import { isEmptyCanvasTarget, openQuickAdd } from '../../../features/canvasInput/quickAdd';
import { dismissNotification, toast } from '../../../state/notifications';
import type { ObjectInfo, WorkflowEdge } from '../../../types';
import { inputGathers, joinInput, sameInput, sameLink } from '../../../utils/inputLinks';
import { ADD_PORT_HANDLE, IO_INPUTS_TYPE, IO_OUTPUTS_TYPE, isIOPanelNode, viewPrefix, wirePort } from '../../../utils/subgraphView';
import type { FlowPoint } from '../canvasModel';
import { REFUSAL_TOAST_ID, explainRefusal, type LinkAttempt, type LinkGraph, type Refusal } from '../connectionRules';
import { adjacencyOf, connectionTypeWarning } from '../model/connections';
import { nodeMeta } from '../model/toGraphNode';
import { REPLACED_TOAST_ID, noteSecondLink, noteSecondPanelLink } from './secondLink';
import type { SubgraphView } from './useSubgraphView';

interface ConnectionsInput {
  view: SubgraphView;
  objectInfo: ObjectInfo;
  outTypeByNodeOutput: ReadonlyMap<string, string>;
  inTypeByNodeInput: ReadonlyMap<string, string>;
  screenToFlow: (point: { x: number; y: number }) => FlowPoint;
  onPushHistory: () => void;
}

// A toast about the latest link: the next link's takes its place.
const TYPE_TOAST_ID = 'connection-type';

/** Where a mouse or touch gesture ended, in screen coordinates. */
function pointerOf(event: MouseEvent | TouchEvent): { x: number; y: number } | null {
  if ('changedTouches' in event) {
    const touch = event.changedTouches[0];
    return touch ? { x: touch.clientX, y: touch.clientY } : null;
  }
  return { x: event.clientX, y: event.clientY };
}

function refusalMessage(t: TFunction, refusal: Refusal, source: string, target: string, port?: string): string {
  switch (refusal) {
    case 'loop': return t('canvas.connection.refused.loop', { source, target });
    case 'same-direction': return t('canvas.connection.refused.sameDirection');
    case 'self': return t('canvas.connection.refused.self');
    case 'boundary': return t('canvas.connection.refused.boundary');
    case 'subgraph-port': return t('canvas.connection.refused.subgraphPort', { port, target });
  }
}

export function useConnections({ view, objectInfo, outTypeByNodeOutput, inTypeByNodeInput, screenToFlow, onPushHistory }: ConnectionsInput) {
  const { t } = useTranslation();
  const { edges: viewEdges, refs, emitEdges, emitRoot } = view;

  // What a refusal is judged on: the links of the level on screen (memoized on
  // edges, so a drag does not rebuild it per hovered port) and its boundary panels.
  const prefix = viewPrefix(view.path);
  const atRoot = view.path.length === 0;
  const linkGraph = useMemo<LinkGraph>(() => ({
    adjacency: adjacencyOf(viewEdges),
    boundary: atRoot ? undefined : { inputs: `${prefix}${IO_INPUTS_TYPE}`, outputs: `${prefix}${IO_OUTPUTS_TYPE}` },
  }), [viewEdges, prefix, atRoot]);
  const explain = useCallback((attempt: LinkAttempt) => explainRefusal(attempt, linkGraph), [linkGraph]);

  // The name a message gives a node: its title, else its tool's name. A
  // boundary panel is named by what it stands for, never by its internal type.
  const titleOf = useCallback((id: string) => {
    const node = refs.nodes.current.find(n => n.id === id);
    if (!node) return id;
    if (isIOPanelNode(node)) {
      return t(node.type === IO_INPUTS_TYPE ? 'canvas.subgraphInputsTitle' : 'canvas.subgraphOutputsTitle');
    }
    return node.ui?.title || nodeMeta(node, objectInfo)?.display_name || node.type || id;
  }, [refs, objectInfo, t]);

  const gathers = useCallback((nodeId: string, input: string) => {
    const node = refs.nodes.current.find(n => n.id === nodeId);
    return inputGathers(node, node && nodeMeta(node, objectInfo), input);
  }, [refs, objectInfo]);

  // The subgraph port that already feeds an inner input which takes one value,
  // if one does. The run uses the port's value and ignores a second link there,
  // and unpacking the subgraph used to swap the two silently, so such a link is
  // refused rather than drawn. An input that gathers keeps taking both.
  const portFeeding = useCallback((nodeId: string, input: string): string | null => {
    const path = refs.path.current;
    if (path.length === 0 || gathers(nodeId, input)) return null;
    const inputsId = `${viewPrefix(path)}${IO_INPUTS_TYPE}`;
    const fed = refs.edges.current.find(e => e.from.node === inputsId && e.to.node === nodeId && e.to.input === input);
    return fed ? fed.from.output : null;
  }, [refs, gathers]);

  // What the message about an input's second link needs (secondLink).
  const host = useMemo(() => ({ refs, emitEdges, objectInfo, onPushHistory, t }), [refs, emitEdges, objectInfo, onPushHistory, t]);

  const refuse = useCallback((refusal: Refusal, source: string, target: string, port?: string) => {
    toast.warning(refusalMessage(t, refusal, titleOf(source), titleOf(target), port), { id: REFUSAL_TOAST_ID });
  }, [t, titleOf]);

  // Writes `next` as one undo step and returns how to take `made` back: the
  // link it was moved from comes back (`before`, for a moved link end), and so
  // do the links its input gave up (`replaced`), which a toast names. A link
  // comes back only while it still makes sense: both its nodes are there, its
  // input is free (one that gathers always is) and it closes no loop; otherwise
  // Undo says so (and a moved end that cannot go back stays where it is).
  const commitLink = useCallback((next: WorkflowEdge[], made: WorkflowEdge, before: WorkflowEdge | null, replaced: WorkflowEdge[]) => {
    emitEdges(next);
    onPushHistory();
    const undo = () => {
      dismissNotification(REPLACED_TOAST_ID);
      dismissNotification(TYPE_TOAST_ID);
      const current = refs.edges.current;
      const now = current.find(e => e.id === made.id);
      // Changed since, by an edit or an undo: it is not this link any more.
      if (!now || !sameLink(now, made)) return;
      const present = new Set(refs.nodes.current.map(n => n.id));
      const levelPrefix = viewPrefix(refs.path.current);
      const boundary = refs.path.current.length
        ? { inputs: `${levelPrefix}${IO_INPUTS_TYPE}`, outputs: `${levelPrefix}${IO_OUTPUTS_TYPE}` }
        : undefined;
      const fits = (edge: WorkflowEdge, edges: readonly WorkflowEdge[]) => present.has(edge.from.node) && present.has(edge.to.node)
        && !edges.some(e => (gathers(edge.to.node, edge.to.input) ? sameLink : sameInput)(e, edge))
        && explainRefusal(
          { fromNode: edge.from.node, fromType: 'source', toNode: edge.to.node, toType: 'target' },
          { adjacency: adjacencyOf(edges), boundary },
        ) === null;
      const rest = current.filter(e => e.id !== made.id);
      if (before && !fits(before, rest)) {
        toast.info(t('canvas.connection.notRestored'), { message: t('canvas.connection.notRestoredReason') });
        return;
      }
      if (before) rest.push(before);
      let lost = 0;
      for (const edge of replaced) {
        if (fits(edge, rest)) rest.push(edge); else lost += 1;
      }
      emitEdges(rest);
      onPushHistory();
      if (lost) toast.info(t('canvas.connection.notRestored'), { message: t('canvas.connection.notRestoredReason') });
    };
    const gaveUp = replaced.filter(edge => !sameLink(edge, made));
    if (gaveUp.length) {
      toast.info(t('canvas.connection.replaced', { node: titleOf(gaveUp[0].from.node), output: gaveUp[0].from.output }), {
        id: REPLACED_TOAST_ID,
        actions: [{ label: t('common.undo'), onClick: undo, dismiss: true }],
      });
    } else if (gathers(made.to.node, made.to.input) && !replaced.length && !(before && sameInput(before, made))) {
      noteSecondLink(host, made, next);
    }
    return undo;
  }, [refs, emitEdges, onPushHistory, t, titleOf, gathers, host]);

  const onConnect = useCallback((connection: Connection) => {
    if (!connection.source || !connection.target || !connection.sourceHandle || !connection.targetHandle) return;
    if (connection.source === connection.target) return;

    // Boundary wiring inside a subgraph: a connection touching an IO panel
    // edits the host's params.input_ports / params.output_ports (the engine
    // contract) instead of adding an edge. The visible wire is derived from
    // the port entry, so it appears on its own after the write-back.
    const { path: { current: path }, root: { current: root } } = refs;
    if (path.length > 0) {
      const levelPrefix = viewPrefix(path);
      const inputsId = `${levelPrefix}${IO_INPUTS_TYPE}`;
      const outputsId = `${levelPrefix}${IO_OUTPUTS_TYPE}`;
      if (connection.source === inputsId) {
        if (connection.target === outputsId) return;
        const innerNode = connection.target.slice(levelPrefix.length);
        const portType = connection.sourceHandle === ADD_PORT_HANDLE
          ? (inTypeByNodeInput.get(`${connection.target}:${connection.targetHandle}`) || '*')
          : (outTypeByNodeOutput.get(`${connection.source}:${connection.sourceHandle}`) || '*');
        const port = connection.sourceHandle === ADD_PORT_HANDLE ? null : connection.sourceHandle;
        const joins = gathers(connection.target, connection.targetHandle);
        emitRoot(wirePort(root.nodes, root.edges, path, 'input', port, innerNode, connection.targetHandle, portType, joins));
        onPushHistory();
        if (joins) noteSecondPanelLink(host, port, { node: connection.target, input: connection.targetHandle });
        return;
      }
      if (connection.target === outputsId) {
        if (connection.source === inputsId) return;
        const innerNode = connection.source.slice(levelPrefix.length);
        const portType = connection.targetHandle === ADD_PORT_HANDLE
          ? (outTypeByNodeOutput.get(`${connection.source}:${connection.sourceHandle}`) || '*')
          : (inTypeByNodeInput.get(`${connection.target}:${connection.targetHandle}`) || '*');
        const port = connection.targetHandle === ADD_PORT_HANDLE ? null : connection.targetHandle;
        emitRoot(wirePort(root.nodes, root.edges, path, 'output', port, innerNode, connection.sourceHandle, portType));
        onPushHistory();
        return;
      }
      // Boundary edges themselves are not reconnectable, so a connection
      // landing on a panel handle can only come from the cases above.
      if (connection.source === outputsId || connection.target === inputsId) return;
    }

    const fedBy = portFeeding(connection.target, connection.targetHandle);
    if (fedBy) {
      refuse('subgraph-port', connection.target, connection.target, fedBy);
      return;
    }

    // With the level's prefix, as every id on screen: the messages find the link again by it.
    const newEdge: WorkflowEdge = {
      id: `${viewPrefix(path)}e_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`,
      from: { node: connection.source, output: connection.sourceHandle },
      to: { node: connection.target, input: connection.targetHandle },
    };
    const current = refs.edges.current;
    const joins = gathers(connection.target, connection.targetHandle);
    // Drawn once more, a link that is there already is no edit.
    if (joins && current.some(e => sameLink(e, newEdge))) return;
    // One connection per input slot: the link takes the slot over.
    const undo = joins ? commitLink(joinInput(current, newEdge), newEdge, null, [])
      : commitLink([...current.filter(e => !sameInput(e, newEdge)), newEdge], newEdge, null, current.filter(e => sameInput(e, newEdge)));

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
        id: TYPE_TOAST_ID,
        message: warning,
        actions: [{ label: t('common.undo'), onClick: undo, dismiss: true }],
      });
    }
  }, [refs, emitRoot, onPushHistory, outTypeByNodeOutput, inTypeByNodeInput, commitLink, gathers, portFeeding, refuse, host, t]);

  // Native connection gate: React Flow calls this while the user drags a link
  // and marks the port it is over valid or not. Self-links, cycles and a wire
  // straight across a subgraph are refused; types are advisory, not a gate.
  // Our own type model is not always right -- FastQC's report directory is
  // exactly what MultiQC consumes, yet the declared types disagreed -- so a
  // mismatch is reported on drop instead (see onConnect).
  const isValidConnection = useCallback((conn: Connection | RFEdge): boolean => {
    const { source, target } = conn;
    if (!source || !target) return false;
    return explain({ fromNode: source, fromType: 'source', toNode: target, toType: 'target' }) === null;
  }, [explain]);

  // Native edge reconnection: drag an existing edge's end onto another port.
  // The ref tracks whether a drag actually landed on a valid handle — if it's
  // dropped on empty canvas, onReconnectEnd deletes the edge (React Flow's
  // "reconnect to nowhere = remove" pattern). An end let go of on a port that
  // refuses it stays where it was.
  const edgeReconnectSuccessful = useRef(true);
  const reconnectRefused = useRef(false);
  // A link end being moved also ends in onConnectEnd, before onReconnectEnd.
  const reconnecting = useRef(false);
  const onReconnectStart = useCallback(() => {
    edgeReconnectSuccessful.current = false;
    reconnectRefused.current = false;
    reconnecting.current = true;
  }, []);
  const onReconnect = useCallback((oldEdge: RFEdge, newConn: Connection) => {
    if (!newConn.source || !newConn.target || !newConn.sourceHandle || !newConn.targetHandle) return;
    // A moved link end commits without passing through onConnect, so the
    // subgraph port's claim on the input is checked here too; the end stays
    // where it was.
    const fedBy = portFeeding(newConn.target, newConn.targetHandle);
    if (fedBy) {
      reconnectRefused.current = true;
      edgeReconnectSuccessful.current = true;
      refuse('subgraph-port', newConn.target, newConn.target, fedBy);
      return;
    }
    edgeReconnectSuccessful.current = true;
    const moved: WorkflowEdge = {
      id: oldEdge.id,
      from: { node: newConn.source, output: newConn.sourceHandle },
      to: { node: newConn.target, input: newConn.targetHandle },
    };
    const current = refs.edges.current;
    const before = current.find(e => e.id === oldEdge.id) ?? null;
    const others = current.filter(e => e.id !== oldEdge.id);
    if (!gathers(moved.to.node, moved.to.input)) {
      commitLink([...others.filter(e => !sameInput(e, moved)), moved], moved, before, others.filter(e => sameInput(e, moved)));
      return;
    }
    // Moved onto a link that is there already, one of the two remains, in that
    // one's place; an end moved within its input keeps the place it had.
    const twin = others.find(e => sameLink(e, moved));
    const inPlaceOf = twin ?? (before && sameInput(before, moved) ? before : null);
    const next = inPlaceOf
      ? (twin ? others : current).map(e => (e === inPlaceOf ? { ...e, ...moved } : e))
      : joinInput(others, moved);
    commitLink(next, moved, before, twin ? [twin] : []);
  }, [refs, commitLink, gathers, portFeeding, refuse]);
  const onReconnectEnd = useCallback((_evt: unknown, edge: RFEdge) => {
    if (!edgeReconnectSuccessful.current && !reconnectRefused.current) {
      emitEdges(refs.edges.current.filter(e => e.id !== edge.id));
      onPushHistory();
    }
    edgeReconnectSuccessful.current = true;
    reconnectRefused.current = false;
    reconnecting.current = false;
  }, [refs, emitEdges, onPushHistory]);

  // A new link (or a moved link end) let go of: on a port that refuses it,
  // say why; off any port, a node's body or empty canvas decides, also for a
  // link of a subgraph's boundary panel. The panel's '+' has no type yet, so
  // any port fits a link from it.
  const onConnectEnd = useCallback((event: MouseEvent | TouchEvent, state: FinalConnectionState) => {
    const { fromNode, fromHandle, toHandle } = state;
    // Let go of on the port it started from: a link given up, not one refused
    // (and a moved link end stays where it was).
    if (toHandle && fromHandle && toHandle.nodeId === fromHandle.nodeId && toHandle.id === fromHandle.id
      && toHandle.type === fromHandle.type) {
      if (reconnecting.current) reconnectRefused.current = true;
      return;
    }
    if (toHandle && !state.isValid && fromHandle) {
      if (reconnecting.current) reconnectRefused.current = true;
      const attempt: LinkAttempt = {
        fromNode: fromHandle.nodeId, fromType: fromHandle.type, toNode: toHandle.nodeId, toType: toHandle.type,
      };
      const refusal = explain(attempt);
      const [source, target] = attempt.fromType === 'source' ? [attempt.fromNode, attempt.toNode] : [attempt.toNode, attempt.fromNode];
      if (refusal) refuse(refusal, source, target);
      return;
    }
    if (reconnecting.current || state.isValid || toHandle) return;
    if (!fromNode || !fromHandle?.id) return;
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
      if (!target || isIOPanelNode(target)) return;
      if (target.id === fromNode.id) {
        refuse('self', fromNode.id, fromNode.id);
        return;
      }
      const direction: PortDirection = fromOutput ? 'input' : 'output';
      const ports = portsOfNode(target, nodeMeta(target, objectInfo), direction);
      const links = fromOutput ? refs.edges.current.filter(e => e.to.node === target.id) : [];
      // A free port first, then an input that gathers and does not hold this very link.
      const full = links.filter(e => !gathers(target.id, e.to.input)
        || (e.from.node === fromNode.id && e.from.output === fromHandle.id));
      const port = choosePort(ports, direction, dataType, new Set(links.map(e => e.to.input)))
        ?? choosePort(ports, direction, dataType, new Set(full.map(e => e.to.input)));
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
      const refusal = explain({ fromNode: connection.source, fromType: 'source', toNode: connection.target, toType: 'target' });
      if (refusal) refuse(refusal, connection.source, connection.target);
      else onConnect(connection);
      return;
    }
    if (!isEmptyCanvasTarget(hit)) return;
    openQuickAdd({
      screen: point,
      flow: screenToFlow(point),
      pending: { nodeId: fromNode.id, handleId: fromHandle.id, handleType: fromOutput ? 'source' : 'target', dataType },
    });
  }, [refs, objectInfo, outTypeByNodeOutput, inTypeByNodeInput, screenToFlow, explain, refuse, onConnect, gathers, t]);

  return { onConnect, onConnectEnd, isValidConnection, explain, onReconnectStart, onReconnect, onReconnectEnd };
}
