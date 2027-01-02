// What a live room means for the undo steps of the document it is bound to.
//
// A step holds what this person did. What the room changes is no step: the
// history goes along with it. And a step is taken back, or made again, in the
// document as it is by then, entry by entry, so what someone else did since
// stays. The collaboration unit brings this file with it; a document no room
// has changed goes from graph to graph, and needs none of it.

import { keyOfEntry } from '../../hooks/workflow/rebaseEdit';
import type { WorkflowEdge, WorkflowNode, WorkflowParameter } from '../../types';
import { editedUi, roomSteps, sameLists, type Graph, type RoomChanges } from './documents';
import { stableJson } from '../../utils/stableJson';

type Entry = WorkflowNode | WorkflowEdge;
type Kind = 'nodes' | 'edges';

/** An entry's key among the nodes and the links together: a node and a link may have the same id. */
const keyIn = (kind: Kind, key: string) => `${kind}:${key}`;

function contentOf(entry: Entry): string {
  const { id: _id, node_info: _info, ui, ...content } = entry as WorkflowNode;
  return stableJson({ ...content, ui: editedUi(ui) });
}

/**
 * Whether two entries hold the same, whatever objects they are and in
 * whatever order their fields stand: a room hands a tab its own entries back
 * as new objects, in an order of its own. A node's catalogue entry is no part
 * of it, nor is how far the node is opened.
 */
export function sameContent(a: Entry | undefined, b: Entry | undefined): boolean {
  return a === b || Boolean(a && b && contentOf(a) === contentOf(b));
}

function sameParameters(a: WorkflowParameter[] | undefined, b: WorkflowParameter[] | undefined): boolean {
  return a === b || stableJson(a ?? []) === stableJson(b ?? []);
}

/** `entry` in the place of `shown`: opened as far as that is. */
export function openedAs<T extends Entry>(entry: T, shown: T): T {
  const { ui } = entry as WorkflowNode;
  const paramsExpanded = (shown as WorkflowNode).ui?.paramsExpanded;
  if (ui?.paramsExpanded === paramsExpanded) return entry;
  return { ...entry, ui: paramsExpanded === undefined ? editedUi(ui) : { ...ui, paramsExpanded } };
}

/**
 * Whether to take one thing a change sets, an entry or the parameters:
 * `next` is what it becomes (undefined: it goes), `key` is its `keyIn` (''
 * for the parameters), and `untouched` says whether it is by now what it was
 * before the change.
 */
type Takes = (next: object | undefined, key: string, untouched: () => boolean) => boolean;

/**
 * Applies what differs between `from` and `to` onto `now`. An entry `to`
 * lacks is removed, one only `to` holds is put in at its place there, and one
 * that differs gets its value; the parameters are one value, as they are in a
 * room. The rest stays as it is in `now`, but for a link whose node is gone.
 * `left` counts what `takes` refused; what is as in `to` already is no change.
 */
function applyChange(from: Graph, to: Graph, now: Graph, takes: Takes): { graph: Graph; left: number } {
  let left = 0;
  const changeList = <T extends Entry>(kind: Kind, before: T[], after: T[], list: T[]): T[] => {
    if (before === after) return list;
    const byKey = (items: T[]) => new Map(items.map(item => [keyOfEntry(item), item]));
    const was = byKey(before);
    const next = byKey(after);
    const held = byKey(list);
    const set = new Map<string, T | undefined>();
    for (const key of new Set([...was.keys(), ...next.keys()])) {
      const value = next.get(key);
      if (sameContent(was.get(key), value) || sameContent(held.get(key), value)) continue;
      if (takes(value, keyIn(kind, key), () => sameContent(was.get(key), held.get(key)))) set.set(key, value);
      else left += 1;
    }
    if (set.size === 0) return list;
    const out: T[] = [];
    for (const item of list) {
      const key = keyOfEntry(item);
      const value = set.has(key) ? set.get(key) : item;
      if (value) out.push(openedAs(value, item));
    }
    after.forEach((item, index) => {
      const key = keyOfEntry(item);
      if (set.has(key) && !held.has(key)) out.splice(index, 0, item);
    });
    return out;
  };
  const nodes = changeList('nodes', from.nodes, to.nodes, now.nodes);
  const ids = new Set(nodes.map(node => node.id));
  const linked = (edge: WorkflowEdge) => ids.has(edge.from.node) && ids.has(edge.to.node);
  const links = changeList('edges', from.edges, to.edges, now.edges);
  const edges = links.every(linked) ? links : links.filter(linked);
  let { parameters } = now;
  if (!sameParameters(from.parameters, to.parameters) && !sameParameters(parameters, to.parameters)) {
    if (takes(to.parameters, '', () => sameParameters(from.parameters, now.parameters))) parameters = to.parameters;
    else left += 1;
  }
  return { graph: { nodes, edges, parameters }, left };
}

/**
 * Takes the step between `from` and `to` in the document as it is `now`: undo
 * goes from what the step left to what it found, redo the other way. What
 * someone else changed since is no longer as it is in `from`: it stays as
 * they left it, and `left` counts it.
 */
export function applyStepOnto(from: Graph, to: Graph, now: Graph): { graph: Graph; left: number } {
  if (sameLists(from, now)) return { graph: to, left: 0 };
  return applyChange(from, to, now, (_next, _key, untouched) => untouched());
}

const keysOf = (graph: Graph) => (['nodes', 'edges'] as const)
  .flatMap(kind => graph[kind].map(item => keyIn(kind, keyOfEntry(item))));

function trackRoomChanges(): RoomChanges {
  // What the room did and has not been drawn yet: the entries it handed over,
  // by their objects (an edit makes a new object of an entry and leaves the
  // others as they are), and the `keyIn` of those it removed.
  const made = new WeakSet<object>();
  const removed = new Set<string>();

  const drawn = (shown: Graph) => {
    for (const item of [...shown.nodes, ...shown.edges]) made.delete(item);
    const held = new Set(keysOf(shown));
    for (const key of removed) if (!held.has(key)) removed.delete(key);
  };
  const madeSince = (known: readonly object[], shown: readonly object[]) => {
    const had = new Set(known);
    return shown.some(item => made.has(item) && !had.has(item));
  };
  const has = (known: Graph, shown: Graph): boolean => {
    if (removed.size > 0) {
      const held = new Set(keysOf(shown));
      if (keysOf(known).some(key => removed.has(key) && !held.has(key))) return true;
    }
    return madeSince(known.nodes, shown.nodes) || madeSince(known.edges, shown.edges)
      || Boolean(shown.parameters && known.parameters !== shown.parameters && made.has(shown.parameters));
  };

  return {
    note(before, after) {
      for (const kind of ['nodes', 'edges'] as const) {
        if (before[kind] === after[kind]) continue;
        const had = new Map<string, object>(before[kind].map(item => [keyOfEntry(item), item]));
        for (const item of after[kind]) {
          const key = keyOfEntry(item);
          if (had.get(key) !== item) made.add(item);
          had.delete(key);
          removed.delete(keyIn(kind, key));
        }
        for (const key of had.keys()) removed.add(keyIn(kind, key));
      }
      if (after.parameters && before.parameters !== after.parameters) made.add(after.parameters);
    },
    has,
    follow(known, shown, current) {
      if (!has(known, shown)) return null;
      const { graph, left } = applyChange(known, shown, current, (next, key) => (next ? made.has(next) : removed.has(key)));
      drawn(shown);
      return { graph, all: left === 0 };
    },
    drawn,
    applyStep: applyStepOnto,
  };
}

roomSteps.track = trackRoomChanges;
