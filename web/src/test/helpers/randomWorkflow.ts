// Random workflows with subgraphs inside subgraphs, and what the engine makes
// of one. A move between levels must not change that: the same steps with the
// same settings, each reading the same outputs in the same order. Every step
// carries a number of its own (params.uid), so it is known again whatever its
// id and its level are.
import type { ObjectInfo, WorkflowEdge, WorkflowNode } from '../../types';
import { inputGathers } from '../../utils/inputLinks';
import { getInnerWorkflow, getSubgraphPorts } from '../../utils/subgraphView';

export interface Flow {
  nodes: WorkflowNode[];
  edges: WorkflowEdge[];
}

const required = (inputs: Record<string, string>) => Object.fromEntries(Object.entries(inputs).map(([name, type]) => [name, { type }]));
const step = (id: string, inputs: Record<string, string>, outputs: string[]) => ({
  id, display_name: id, category: 'test', input_types: { required: required(inputs) }, return_names: outputs, return_types: outputs.map(() => 'FILE'),
});

/** `tables` and `images` gather their links; every other input keeps one. */
export const RANDOM_CATALOGUE: ObjectInfo = Object.fromEntries([
  step('source', {}, ['out']),
  step('tool', { reads: 'FILE', extra: 'FILE' }, ['out', 'log']),
  step('report', { tables: 'FILE_LIST', images: 'FILE_LIST', cover: 'FILE' }, ['out']),
  step('retry', { input: 'FILE' }, ['passthrough']),
  step('filter_rows', { table: 'FILE' }, ['out']),
].map(info => [info.id, info])) as unknown as ObjectInfo;

/** A small generator with a seed, so that a failing case can be run again by its number. */
export function dice(seed: number) {
  let state = seed + 0x6d2b79f5;
  const next = () => {
    state = (state + 0x6d2b79f5) | 0;
    let mixed = Math.imul(state ^ (state >>> 15), 1 | state);
    mixed = (mixed + Math.imul(mixed ^ (mixed >>> 7), 61 | mixed)) ^ mixed;
    return ((mixed ^ (mixed >>> 14)) >>> 0) / 4294967296;
  };
  const below = (count: number) => Math.floor(next() * count);
  return {
    chance: (share: number) => next() < share,
    below,
    pick: <T>(items: readonly T[]): T => items[below(items.length)],
    some: <T>(items: readonly T[], share: number): T[] => items.filter(() => next() < share),
  };
}
export type Dice = ReturnType<typeof dice>;

const inputsOf = (type: string) => Object.keys(RANDOM_CATALOGUE[type]?.input_types?.required ?? {});
const outputsOf = (type: string) => (RANDOM_CATALOGUE[type]?.return_names ?? []) as string[];
const gathers = (node: WorkflowNode, input: string) => inputGathers(node, RANDOM_CATALOGUE[node.type], input);

/**
 * A workflow with up to three levels of subgraphs, frames, notes, Retry steps
 * that list steps behind them, and a Filter Rows that names a step by its
 * folder. With `old`, it is a file as earlier versions left some: subgraphs hold
 * steps with the ids of steps elsewhere, and a port and a link lead into one
 * input that takes one value.
 */
export function randomWorkflow(roll: Dice, { old = false } = {}): Flow {
  let count = 0;
  const level = (depth: number): Flow & { folders: string[][] } => {
    const nodes: WorkflowNode[] = [];
    const edges: WorkflowEdge[] = [];
    const folders: string[][] = [];
    const add = (type: string, params: Record<string, unknown> = {}): WorkflowNode => {
      count += 1;
      const id = old && depth > 0 && roll.chance(0.5) ? `n${1 + roll.below(count)}` : `n${count}`;
      const free = nodes.some(node => node.id === id) ? `n${count}x` : id;
      const node: WorkflowNode = { id: free, type, position: [roll.below(40) * 40, roll.below(20) * 40], params: { uid: count, ...params } };
      nodes.push(node);
      return node;
    };
    const outputs: Array<{ node: string; output: string }> = [];
    const wire = (node: WorkflowNode, input: string, several: boolean) => {
      const from = several ? roll.some(outputs, 0.4) : outputs.length && roll.chance(0.75) ? [roll.pick(outputs)] : [];
      for (const source of from) {
        edges.push({ id: `l${edges.length}_${source.node}_${node.id}`, from: { ...source }, to: { node: node.id, input } });
      }
    };
    const size = depth === 0 ? 4 + roll.below(8) : 1 + roll.below(6);
    for (let index = 0; index < size; index += 1) {
      if (depth < 3 && roll.chance(depth === 0 ? 0.3 : 0.2)) {
        const inner = level(depth + 1);
        const host = add('subgraph', { workflow: { version: '2.0', app: 'bionodulo', name: 'Inner', description: '', nodes: inner.nodes, edges: inner.edges, outputs: {} } });
        delete host.params.uid;
        const taken = new Set(inner.edges.map(edge => `${edge.to.node} ${edge.to.input}`));
        const inPorts = [];
        const outPorts = [];
        for (const node of inner.nodes) {
          const slots = node.type === 'subgraph' ? getSubgraphPorts(node, 'input_ports').map(port => port.name) : inputsOf(node.type);
          for (const slot of slots) {
            const several = gathers(node, slot);
            // An input for one value has one feeder, as the editor lets a person draw it.
            const free = !taken.has(`${node.id} ${slot}`) || (old && roll.chance(0.5));
            const ports = several ? roll.below(3) : free && roll.chance(0.5) ? 1 : 0;
            for (let port = 0; port < ports; port += 1) {
              inPorts.push({ name: `in__${node.id}__${slot}${port ? `_${port + 1}` : ''}`, type: 'FILE', innerNodeId: node.id, innerSlot: slot });
            }
          }
          const outs = node.type === 'subgraph' ? getSubgraphPorts(node, 'output_ports').map(port => port.name) : outputsOf(node.type);
          for (const slot of outs) if (roll.chance(0.4)) outPorts.push({ name: `out__${node.id}__${slot}`, type: 'FILE', innerNodeId: node.id, innerSlot: slot });
        }
        host.params.input_ports = inPorts;
        host.params.output_ports = outPorts;
        for (const port of inPorts) wire(host, port.name, false);
        outputs.push(...outPorts.map(port => ({ node: host.id, output: port.name })));
        folders.push([host.id], ...inner.folders.map(folder => [host.id, ...folder]));
        continue;
      }
      const node = add(roll.pick(['source', 'tool', 'tool', 'tool', 'report', 'retry', 'note']), { q: roll.below(100) });
      for (const input of inputsOf(node.type)) wire(node, input, gathers(node, input));
      outputs.push(...outputsOf(node.type).map(output => ({ node: node.id, output })));
      if (node.type !== 'note') folders.push([node.id]);
    }
    const steps = nodes.filter(node => node.type !== 'note');
    for (const node of nodes) {
      if (node.type !== 'retry' || !roll.chance(0.7)) continue;
      const listed = roll.some(steps, 0.3).filter(other => other !== node).map(other => other.id);
      node.params.only_retry_specific_nodes = roll.chance(0.2) ? listed : listed.join(roll.pick([',', ', ']));
    }
    if (roll.chance(0.4)) {
      const frame = add('group');
      delete frame.params.uid;
      for (const node of nodes) if (node !== frame && roll.chance(0.5)) node.parentId = frame.id;
    }
    return { nodes, edges, folders };
  };
  const root = level(0);
  if (root.folders.length && roll.chance(0.5)) {
    count += 1;
    root.nodes.push({
      id: `n${count}`, type: 'filter_rows', position: [0, 0], params: { uid: count, column: 'subgraph', value: `${roll.pick(root.folders).join('/')}/` },
    });
  }
  return { nodes: root.nodes, edges: root.edges };
}

/** Every step with the subgraphs around it (ids, outermost first), notes and frames too. */
export function everyStep(nodes: readonly WorkflowNode[], path: string[] = []): Array<{ node: WorkflowNode; path: string[] }> {
  return nodes.flatMap(node => [{ node, path }, ...everyStep(getInnerWorkflow(node)?.nodes ?? [], [...path, node.id])]);
}

/** Every level: the root, and each subgraph's by its path. */
export function everyLevel(flow: Flow, path: string[] = []): Array<Flow & { path: string[] }> {
  return [{ ...flow, path }, ...flow.nodes.flatMap(node => {
    const inner = getInnerWorkflow(node);
    return inner ? everyLevel(inner, [...path, node.id]) : [];
  })];
}

const uidOf = (node: WorkflowNode) => node.params.uid as number | undefined;

export interface EngineStep {
  type: string;
  settings: Record<string, unknown>;
  /** What each fed input reads: `<uid>.<output>` of the steps, in the order of the values. */
  reads: Record<string, string[]>;
}

/**
 * The steps a run of `flow` calls, by their number, as the engine reads the
 * file (bionodulo/execution/engine/inputs.py and subgraph.py): of several links
 * into an input for one value the last counts, a port of the subgraph goes
 * before them, of several ports the last with a value; an input that gathers
 * takes the ports in their order and then the links in theirs. Copies of one
 * step share its number and are listed one after the other.
 */
export function engineView(flow: Flow): Map<number, EngineStep[]> {
  const steps = new Map<number, EngineStep[]>();
  type Reads = (id: string, output: string) => string | null;
  const run = ({ nodes, edges }: Flow, fed: ReadonlyMap<string, string[]>): Reads => {
    const byId = new Map(nodes.map(node => [node.id, node]));
    const within = new Map<string, Reads>();
    const valuesOf = (node: WorkflowNode, input: string): string[] => {
      const ports = fed.get(`${node.id} ${input}`) ?? [];
      const links = edges.filter(edge => edge.to.node === node.id && edge.to.input === input)
        .map(edge => outputOf(edge.from.node, edge.from.output)).filter(value => value !== null);
      if (gathers(node, input)) return [...ports, ...links];
      return (ports.length ? ports : links).slice(-1);
    };
    const inside = (host: WorkflowNode): Reads => {
      const known = within.get(host.id);
      if (known) return known;
      const handed = new Map<string, string[]>();
      for (const port of getSubgraphPorts(host, 'input_ports')) {
        const place = `${port.innerNodeId} ${port.innerSlot}`;
        const values = valuesOf(host, port.name);
        if (values.length) handed.set(place, [...(handed.get(place) ?? []), ...values]);
      }
      const reads = run(getInnerWorkflow(host)!, handed);
      within.set(host.id, reads);
      return reads;
    };
    const outputOf: Reads = (id, output) => {
      const node = byId.get(id);
      if (!node) return null;
      if (node.type !== 'subgraph') return `${uidOf(node)}.${output}`;
      const port = getSubgraphPorts(node, 'output_ports').find(candidate => candidate.name === output);
      return port ? inside(node)(port.innerNodeId, port.innerSlot) : null;
    };
    for (const node of nodes) {
      if (node.type === 'subgraph') inside(node);
      const uid = uidOf(node);
      if (uid === undefined || node.type === 'note') continue;
      const { only_retry_specific_nodes: _listed, value, ...settings } = node.params;
      steps.set(uid, [...(steps.get(uid) ?? []), {
        type: node.type,
        settings: node.type === 'filter_rows' ? settings : { ...settings, value },
        reads: Object.fromEntries(inputsOf(node.type).map(input => [input, valuesOf(node, input)])),
      }]);
    }
    return outputOf;
  };
  run(flow, new Map());
  return steps;
}

/** The numbers of the steps among `nodes` and in the subgraphs among them, notes left out. */
const stepsIn = (nodes: readonly WorkflowNode[]) => everyStep(nodes).filter(({ node }) => node.type !== 'note')
  .map(({ node }) => uidOf(node)).filter(uid => uid !== undefined).sort((a, b) => a - b);

/** The numbers of the steps a Retry step covers: the steps its list names on its level, a subgraph with all the steps in it. */
export function retried(flow: Flow): Map<number, Set<number>> {
  const covered = new Map<number, Set<number>>();
  for (const { nodes } of everyLevel(flow)) {
    for (const node of nodes) {
      if (node.type !== 'retry') continue;
      const value = node.params.only_retry_specific_nodes;
      const names = Array.isArray(value) ? value.map(String) : String(value ?? '').split(',').map(name => name.trim());
      const meant = nodes.filter(other => names.includes(other.id));
      covered.set(uidOf(node)!, new Set(stepsIn(meant)));
    }
  }
  return covered;
}

/** What the Filter Rows of the workflow names by its folder: the numbers of the steps in it; null when no step has that folder. */
export function filtered(flow: Flow): number[] | null {
  const filter = everyStep(flow.nodes).find(({ node }) => node.type === 'filter_rows')?.node;
  const place = String(filter?.params.value ?? '').replace(/\/$/, '');
  const found = everyStep(flow.nodes).find(({ node, path }) => [...path, node.id].join('/') === place);
  return found ? stepsIn([found.node]) : null;
}
