import * as Y from 'yjs';
import type { RoomDocs } from '../../collab/roomDocs';
import type { RoomHost } from '../../collab/roomSync';
import { roomContentId, workflowToDoc, writeRoomStamp } from '../../collab/yjsDoc';
import type { Workflow, WorkflowNode } from '../../types';

/** A tab as a test holds it: what the room's host reads and replaces. */
export interface TabRef {
  current: Workflow | null;
}

export function node(id: string, params: Record<string, unknown> = {}): WorkflowNode {
  return { id, type: 'fastqc', position: [0, 0], params };
}

export function workflow(id: string, name: string, nodes: WorkflowNode[], more: Partial<Workflow> = {}): Workflow {
  return {
    id, version: '2.0', app: 'bionodulo', name, description: '', nodes, edges: [], outputs: {}, parameters: [],
    ...more,
  };
}

/**
 * The host of a room for a tab the test holds. By default the person hosts a
 * room of the app's own backend, alone in it, with nothing remembered and no
 * answer to a question; a test names what its case is about.
 */
export function roomHost(tab: TabRef, overrides: Partial<RoomHost> = {}): RoomHost {
  return {
    getWorkflow: () => tab.current,
    applyRemote: change => { tab.current = { ...tab.current!, ...change(tab.current!) }; },
    role: () => 'localHost',
    canWrite: () => true,
    countOthers: () => 0,
    savedBase: () => null,
    matched: () => undefined,
    leftUnconfirmed: () => undefined,
    delivered: () => true,
    noteMatched: () => undefined,
    beforeReplace: () => undefined,
    ask: async () => null,
    keepCopy: () => undefined,
    ...overrides,
  };
}

/** What the room's server holds, handed to a participant's document as the room's content arriving. */
export function syncFrom(server: Y.Doc, client: Y.Doc): void {
  Y.applyUpdate(client, Y.encodeStateAsUpdate(server), 'remote');
}

/**
 * A room document that holds this workflow, as some earlier session left it.
 * `stamp`: the saved revision the room says it holds, of this content or of
 * the `workflow` named.
 */
export function roomOf(content: Workflow, stamp?: { revision: string; workflow?: Workflow }): Y.Doc {
  const server = new Y.Doc();
  workflowToDoc(content, server);
  if (stamp) writeRoomStamp(server, { revision: stamp.revision, content: roomContentId(stamp.workflow ?? content) });
  return server;
}

/** A participant's document after the room's content has arrived in it. */
export function arrived(server: Y.Doc): Y.Doc {
  const doc = new Y.Doc();
  syncFrom(server, doc);
  return doc;
}

/** What a participant's document holds and the server does not, sent as the socket would. */
export function syncTo(client: Y.Doc, server: Y.Doc): void {
  Y.applyUpdate(server, Y.encodeStateAsUpdate(client, Y.encodeStateVector(server)), 'remote');
}

/** The nodes a document holds, by id, each with its values. */
export function roomNodes(doc: Y.Doc): Array<[string, unknown]> {
  return Array.from(doc.getMap('nodes').entries())
    .map(([id, stored]): [string, unknown] => [id, (stored as { params?: unknown }).params])
    .sort(([a], [b]) => (a < b ? -1 : 1));
}

/** The nodes of a tab in the same form. */
export function tabNodes(tab: Workflow | null): Array<[string, unknown]> {
  return (tab?.nodes ?? []).map((item): [string, unknown] => [item.id, item.params]).sort(([a], [b]) => (a < b ? -1 : 1));
}

/**
 * The room answers a state request sent now: everything written into the
 * document of this workflow so far is known to be in the room. For a test that
 * drives the connection itself and moves the updates by hand.
 */
export function roomAnswers(docs: RoomDocs, workflowId: string): void {
  const { delivery } = docs.get(workflowId)!;
  delivery.requested();
  delivery.answered();
}

/**
 * The room's content arrived over a connection and the room has said something
 * since: nothing written into this document is known to be only here, which is
 * all a cloud room can say (RoomDelivery.carried). For a test that drives the
 * connection itself.
 */
export function roomCarried(docs: RoomDocs, workflowId: string): void {
  const { delivery } = docs.get(workflowId)!;
  delivery.arrived();
  delivery.heard();
}
