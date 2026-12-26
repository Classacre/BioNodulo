// The one rule for the ids of steps, for everything that moves or copies them
// (group, unpack, cut, paste, duplicate, Alt+drag, snippets, templates):
//
// - No two steps of a workflow have one id, at whatever level they are.
// - A step that is moved keeps its id. It gets another one only where a step
//   that is there already has it, which files from before this rule can bring.
// - A copy gets ids of its own. The steps inside a copied group keep theirs
//   only when the workflow has no such step.
// - What names a step by its id follows it: links, the frame it lies in, the
//   ports of the group around it, and the settings below. A comment names the
//   place its step had when it was written; findStep finds the step from it.
import { newNodeId } from '../features/canvasInput/createNode';
import type { WorkflowEdge, WorkflowNode } from '../types';
import { getInnerWorkflow, getSubgraphPorts } from './subgraphView';

export interface Level {
  nodes: WorkflowNode[];
  edges: WorkflowEdge[];
}

/** Ids are told apart as the engine tells them apart: a step's id is the name of its folder, so case does not count. */
export const idKey = (id: string) => id.toLowerCase();

/** The ids of all steps, at every level. */
export function idsInUse(nodes: readonly WorkflowNode[], found = new Set<string>()): Set<string> {
  for (const node of nodes) {
    found.add(idKey(node.id));
    const inner = getInnerWorkflow(node);
    if (inner) idsInUse(inner.nodes, found);
  }
  return found;
}

/** A link's id from its ends; unique because a source is linked to an input once. */
export function linkId(from: WorkflowEdge['from'], to: WorkflowEdge['to']): string {
  return `${from.node}:${from.output}->${to.node}:${to.input}`;
}

/** The one setting that lists other steps of its level, by step type: ids with commas between them, or a list of ids. */
const LISTS_STEPS: Readonly<Record<string, string>> = { retry: 'only_retry_specific_nodes' };

/** The setting of `node` that lists other steps, when it names any. */
export function stepListKey(node: WorkflowNode): string | undefined {
  const key = LISTS_STEPS[node.type];
  return key && node.params?.[key]?.toString().trim() ? key : undefined;
}

/** `node` with the steps its setting lists under the names `ids` gives them; the text around the ids stays. */
export function renameListed(node: WorkflowNode, ids: ReadonlyMap<string, string>): WorkflowNode {
  const key = stepListKey(node);
  if (!key) return node;
  const rename = (value: unknown) => String(value).replace(/[^,\s][^,]*/g, item => {
    const id = item.trimEnd();
    return (ids.get(id) ?? id) + item.slice(id.length);
  });
  const value = node.params[key];
  return { ...node, params: { ...node.params, [key]: Array.isArray(value) ? value.map(rename) : rename(value) } };
}

/**
 * `nodes` with every setting that names a step by its folder in the run
 * following `folders` (old folder to new), at every level. The folder of a step
 * is the ids of the groups around it and its own with "/" between them; Campaign
 * Results Builder writes it into the column "subgraph" of its table, by which
 * Filter Rows picks the rows of one loop. A level without such a setting stays
 * the same object.
 */
export function renameFolders(nodes: WorkflowNode[], folders: ReadonlyMap<string, string>): WorkflowNode[] {
  let changed = false;
  const next = nodes.map(node => {
    const { column, value } = node.params ?? {};
    if (node.type === 'filter_rows' && column === 'subgraph' && typeof value === 'string') {
      const parts = value.split('/');
      for (let length = parts.length; length > 0; length -= 1) {
        const folder = folders.get(parts.slice(0, length).join('/'));
        if (folder === undefined) continue;
        const renamed = [folder, ...parts.slice(length)].join('/');
        if (renamed === value) break;
        changed = true;
        return { ...node, params: { ...node.params, value: renamed } };
      }
    }
    const inner = getInnerWorkflow(node);
    const held = inner && renameFolders(inner.nodes, folders);
    if (!inner || held === inner.nodes) return node;
    changed = true;
    return { ...node, params: { ...node.params, workflow: { ...(node.params.workflow as object), nodes: held } } };
  });
  return changed ? next : nodes;
}

/**
 * The steps of a copy with ids of their own, and everything among them that
 * names one of them following. `taken` holds the ids that are in use (idKey)
 * and gets the new ones. With `keep`, for steps that are moved, a free id stays;
 * the steps inside groups always keep a free one. `path` is the level they are
 * put on. `ids` leads from the ids they had on that level to the new ones.
 */
export function withOwnIds(
  level: Level, taken: Set<string>, { keep = false, path = [] }: { keep?: boolean; path?: readonly string[] } = {},
): Level & { ids: Map<string, string> } {
  const folders = new Map<string, string>();
  interface Renamed extends Level { ids: Map<string, string>; names: Map<string, string> }
  const rename = ({ nodes, edges }: Level, keepFree: boolean, was: string, is: string): Renamed => {
    const ids = new Map<string, string>();
    for (const node of nodes) {
      const id = keepFree && !taken.has(idKey(node.id)) ? node.id : newNodeId(node.type);
      taken.add(idKey(id));
      ids.set(node.id, id);
      folders.set(`${was}${node.id}`, `${is}${id}`);
    }
    const nameOf = (id: string) => ids.get(id) ?? id;
    const within = new Map(nodes.flatMap(node => {
      const inner = getInnerWorkflow(node);
      return inner ? [[node, rename(inner, true, `${was}${node.id}/`, `${is}${nameOf(node.id)}/`)] as const] : [];
    }));
    // Beside a group a list still names the step that went into it (utils/subgraph.ts).
    const names = new Map([...[...within.values()].flatMap(held => [...held.names]), ...ids]);
    return {
      ids,
      names,
      nodes: nodes.map(node => {
        const next = { ...renameListed(node, names), id: nameOf(node.id) };
        // A frame can be listed after its members, so this reads the full map.
        if (node.parentId) next.parentId = nameOf(node.parentId);
        const held = within.get(node);
        if (!held) return next;
        const portsOf = (side: 'input_ports' | 'output_ports') => getSubgraphPorts(node, side)
          .map(port => ({ ...port, innerNodeId: held.ids.get(port.innerNodeId) ?? port.innerNodeId }));
        next.params = {
          ...next.params,
          workflow: { ...(node.params.workflow as object), nodes: held.nodes, edges: held.edges },
          input_ports: portsOf('input_ports'),
          output_ports: portsOf('output_ports'),
        };
        return next;
      }),
      edges: edges.map(edge => ({
        ...edge, from: { ...edge.from, node: nameOf(edge.from.node) }, to: { ...edge.to, node: nameOf(edge.to.node) },
      })),
    };
  };
  const base = path.map(id => `${id}/`).join('');
  const { nodes, edges, ids } = rename(level, keep, base, base);
  return { nodes: renameFolders(nodes, folders), edges, ids };
}

/**
 * The id a step gets when it leaves a group for a level where another step has
 * its id. It is made from the place the step had, so two people who unpack the
 * group at once in a shared session get the same step, and findStep finds the
 * step of a comment that names the old place.
 */
export function idFromPlace(type: string, place: string): string {
  let hash = 0x811c9dc5;
  for (let index = 0; index < place.length; index += 1) hash = Math.imul(hash ^ place.charCodeAt(index), 0x01000193);
  return `${type}_${(hash >>> 0).toString(16).padStart(8, '0')}`;
}

/** Where a step is: the groups around it, outermost first, and the step. */
export interface FoundStep {
  node: WorkflowNode;
  path: string[];
}

/**
 * The step a comment is on. `named` is the place the step had when the comment
 * was written: the ids of the groups around it and its own, with "." between
 * them. The step may have gone into a group or come out of one since, so it is
 * found by its own id; where several steps have that id, as in files with old
 * copies, the one that shares the most of the place counts.
 */
export function findStep(nodes: readonly WorkflowNode[], named: string): FoundStep | null {
  // The place, and what is left of it without the outermost groups. An id may hold a dot.
  const tails = [named];
  for (let dot = named.indexOf('.'); dot >= 0; dot = named.indexOf('.', dot + 1)) tails.push(named.slice(dot + 1));
  let found: FoundStep | null = null;
  let shared = 0;
  const visit = (level: readonly WorkflowNode[], path: string[]) => {
    for (const node of level) {
      const place = [...path, node.id].join('.');
      const tail = tails.find(end => `.${place}`.endsWith(`.${end}`) || node.id === idFromPlace(node.type, end));
      // Groups that came around the step since stand between the ones it named.
      const head = `.${named.slice(0, named.length - (tail?.length ?? 0))}`;
      const length = place === named ? Infinity
        : tail === undefined ? 0 : path.reduce((sum, id) => (head.includes(`.${id}.`) ? sum + id.length : sum), tail.length);
      if (length > shared) {
        found = { node, path };
        shared = length;
      }
      const inner = getInnerWorkflow(node);
      if (inner) visit(inner.nodes, [...path, node.id]);
    }
  };
  visit(nodes, []);
  return found;
}
