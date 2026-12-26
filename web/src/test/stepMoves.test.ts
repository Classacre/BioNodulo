// Whatever moves or copies steps between the levels of a workflow (group,
// unpack, cut and paste, duplicate) leaves the engine with the same steps,
// settings and links, on random workflows with subgraphs inside subgraphs.
// STEP_MOVES=<first>:<count> runs other seeds than the ones below.
import { describe, expect, it } from 'vitest';
import { instantiate, serializeSelection } from '../components/canvas/clipboard';
import { boundaryOfCut, restoreBoundary } from '../components/canvas/model/cutBoundary';
import { groupAround } from '../components/canvas/model/layout';
import { remapTemplateWorkflow } from '../features/templates/templateIds';
import type { WorkflowNode } from '../types';
import { inputGathers } from '../utils/inputLinks';
import { findStep, idsInUse } from '../utils/stepIds';
import { groupSteps, unpackSteps } from '../utils/subgraph';
import { deriveView, getInnerWorkflow, getSubgraphPorts, resolveLevel, viewPrefix, writeViewBack } from '../utils/subgraphView';
import {
  RANDOM_CATALOGUE, dice, engineView, everyLevel, everyStep, filtered, randomWorkflow, retried, type Dice, type Flow,
} from './helpers/randomWorkflow';

const [FIRST, COUNT] = (process.env.STEP_MOVES ?? '1:2000').split(':').map(Number);

const gathersOn = (nodes: readonly WorkflowNode[]) => (id: string, input: string) => {
  const node = nodes.find(candidate => candidate.id === id);
  return inputGathers(node, node && RANDOM_CATALOGUE[node.type], input);
};
const levelAt = (flow: Flow, path: string[]) => resolveLevel(flow.nodes, flow.edges, path)!;
const group = (flow: Flow, path: string[], ids: string[]) => groupSteps(flow, path, ids, 'Group', gathersOn(levelAt(flow, path).nodes));
const unpack = (flow: Flow, path: string[], id: string) => unpackSteps(
  flow, path, id, gathersOn(getInnerWorkflow(levelAt(flow, path).nodes.find(node => node.id === id)!)!.nodes),
);

/** Whether the picked nodes can be one step: no way leads out of them and back in through another. */
function inOnePiece({ nodes, edges }: Flow, picked: ReadonlySet<string>): boolean {
  const behind = new Set<string>();
  const queue = edges.filter(edge => picked.has(edge.from.node) && !picked.has(edge.to.node)).map(edge => edge.to.node);
  while (queue.length) {
    const id = queue.pop()!;
    if (behind.has(id)) continue;
    behind.add(id);
    for (const edge of edges) if (edge.from.node === id) queue.push(edge.to.node);
  }
  return nodes.every(node => !behind.has(node.id) || !picked.has(node.id));
}

/**
 * What the engine makes of a workflow, the values of a gathering input in their
 * order. Only the inputs in `mixed` (`<uid>.<input>`) are compared in any order:
 * inside a subgraph the values of its ports come before those of the links
 * there, so an input that reads from inside and from outside a group cannot
 * keep an order in which the two alternate.
 */
function view(flow: Flow, mixed: ReadonlySet<string> = new Set()) {
  return Object.fromEntries([...engineView(flow)].sort(([a], [b]) => a - b).map(([uid, copies]) => [uid, copies.map(step => ({
    ...step, reads: Object.fromEntries(Object.entries(step.reads).map(([input, values]) => (
      [input, mixed.has(`${uid}.${input}`) ? [...values].sort() : values]
    ))),
  }))]));
}

/** The inputs of the picked steps that read from picked steps and from others. */
function readFromBothSides({ nodes, edges }: Flow, picked: ReadonlySet<string>): Set<string> {
  const sides = new Map<string, Set<boolean>>();
  for (const edge of edges) {
    const target = nodes.find(node => node.id === edge.to.node)!;
    if (!picked.has(target.id) || !target.params.uid) continue;
    const input = `${target.params.uid}.${edge.to.input}`;
    sides.set(input, (sides.get(input) ?? new Set()).add(picked.has(edge.from.node)));
  }
  return new Set([...sides].filter(([, kinds]) => kinds.size > 1).map(([input]) => input));
}

/** The inputs of the steps in a subgraph that its ports feed from links on its level and from ports of the subgraph around that. */
function fedFromTwoLevels(level: Flow, host: WorkflowNode, held: ReadonlyArray<{ innerNodeId: string; innerSlot: string }>): Set<string> {
  const sides = new Map<string, Set<boolean>>();
  for (const port of getSubgraphPorts(host, 'input_ports')) {
    const target = getInnerWorkflow(host)!.nodes.find(node => node.id === port.innerNodeId)!;
    const input = `${target.params.uid}.${port.innerSlot}`;
    const kinds = sides.get(input) ?? new Set<boolean>();
    if (level.edges.some(edge => edge.to.node === host.id && edge.to.input === port.name)) kinds.add(true);
    if (held.some(outer => outer.innerNodeId === host.id && outer.innerSlot === port.name)) kinds.add(false);
    sides.set(input, kinds);
  }
  return new Set([...sides].filter(([, kinds]) => kinds.size > 1).map(([input]) => input));
}

/** What must hold of any workflow the editor leaves: ids, links, ports and frames that lead somewhere. */
function expectWhole(flow: Flow, wasUnique: boolean) {
  for (const { nodes, edges, path } of everyLevel(flow)) {
    const ids = nodes.map(node => node.id);
    expect(new Set(ids.map(id => id.toLowerCase())).size, 'an id once on a level').toBe(ids.length);
    expect(new Set(edges.map(edge => edge.id)).size, 'a link id once on a level').toBe(edges.length);
    const known = new Set(ids);
    for (const edge of edges) {
      expect(known.has(edge.from.node) && known.has(edge.to.node), 'a link between two steps').toBe(true);
      const [from, to] = [edge.from.node, edge.to.node].map(id => nodes.find(node => node.id === id)!);
      if (from.type === 'subgraph') expect(getSubgraphPorts(from, 'output_ports').map(port => port.name)).toContain(edge.from.output);
      if (to.type === 'subgraph') expect(getSubgraphPorts(to, 'input_ports').map(port => port.name)).toContain(edge.to.input);
    }
    for (const node of nodes) {
      if (node.type !== 'subgraph') continue;
      const inside = new Set(getInnerWorkflow(node)!.nodes.map(inner => inner.id));
      for (const side of ['input_ports', 'output_ports'] as const) {
        const ports = getSubgraphPorts(node, side);
        expect(new Set(ports.map(port => port.name)).size).toBe(ports.length);
        for (const port of ports) expect(inside.has(port.innerNodeId), `${[...path, node.id].join('/')} ${port.name}`).toBe(true);
      }
    }
  }
  if (wasUnique) expect(idsInUse(flow.nodes).size, 'an id once in the workflow').toBe(everyStep(flow.nodes).length);
}

/** The frame of each numbered step, by the frame's id. */
const frames = (flow: Flow) => Object.fromEntries(everyLevel(flow).flatMap(({ nodes }) => nodes
  .filter(node => node.params.uid && nodes.some(frame => frame.id === node.parentId && frame.type === 'group'))
  .map(node => [node.params.uid, node.parentId])));
const lists = (flow: Flow) => Object.fromEntries(everyStep(flow.nodes).filter(({ node }) => node.type === 'retry')
  .map(({ node }) => [node.params.uid, node.params.only_retry_specific_nodes]));
/** The step a comment made on each numbered step is found on. */
const commented = (flow: Flow, places: ReadonlyMap<number, string>) => [...places].map(([uid, place]) => [uid, findStep(flow.nodes, place)?.node.params.uid]);
/** Where a comment on each numbered step says it is; of the steps whose id another one has as well, a place alone does not always tell which was meant. */
const placesOf = (flow: Flow) => {
  const steps = everyStep(flow.nodes);
  const times = new Map<string, number>();
  for (const { node } of steps) times.set(node.id, (times.get(node.id) ?? 0) + 1);
  return new Map(steps.filter(({ node }) => node.params.uid && times.get(node.id) === 1)
    .map(({ node, path }) => [node.params.uid as number, [...path, node.id].join('.')]));
};

/** A level at random with at least two nodes that are steps or frames, and some of them. */
function pickOn(roll: Dice, flow: Flow, least: number) {
  const levels = everyLevel(flow).filter(level => level.nodes.length >= least);
  if (!levels.length) return null;
  const level = roll.pick(levels);
  let ids = roll.some(level.nodes, 0.45).map(node => node.id);
  while (ids.length < least) ids = [...new Set([...ids, roll.pick(level.nodes).id])];
  return { path: level.path, level, ids };
}

const seeds = Array.from({ length: COUNT }, (_, index) => FIRST + index);
const LIMIT = 120_000; // Some thousand workflows on a busy computer.

/** Runs `check` for every seed; a failure names the seed. */
function forAll(check: (roll: Dice, flow: Flow, unique: boolean) => boolean | void) {
  let done = 0;
  for (const seed of seeds) {
    const roll = dice(seed);
    const flow = randomWorkflow(roll, { old: seed % 4 === 0 });
    const unique = idsInUse(flow.nodes).size === everyStep(flow.nodes).length;
    const before = JSON.stringify(flow);
    try {
      if (check(roll, flow, unique) !== false) done += 1;
      // An edit never changes the workflow it was made from: Undo shows that one again.
      expect(JSON.stringify(flow)).toBe(before);
    } catch (error) {
      (error as Error).message = `seed ${seed}: ${(error as Error).message}`;
      throw error;
    }
  }
  return done;
}

describe('on random workflows', () => {
  it('a group keeps every link and value, at any depth, and unpacking it gives everything back', () => {
    let nested = 0;
    const done = forAll((roll, flow, unique) => {
      const picked = pickOn(roll, flow, 2);
      if (!picked) return false;
      const { path, level, ids } = picked;
      const places = placesOf(flow);
      const made = group(flow, path, ids)!;
      const mixed = readFromBothSides(level, new Set(ids));
      expectWhole(made, unique);
      expect(commented(made, places)).toEqual(commented(flow, places));
      if (inOnePiece(level, new Set(ids))) {
        expect(view(made, mixed)).toEqual(view(flow, mixed));
        expect(filtered(made)).toEqual(filtered(flow));
        // What a Retry step stands for, a group of it included.
        const covered = retried(made);
        for (const [uid, steps] of retried(flow)) {
          if (level.nodes.some(node => node.params.uid === uid && ids.includes(node.id))) continue;
          for (const other of steps) expect(covered.get(uid)!.has(other), `Retry ${uid} on ${other}`).toBe(true);
        }
      }
      const back = unpack(made, path, made.subgraphId)!;
      expect([back.droppedLinks, back.lostLinks]).toEqual([0, 0]);
      expectWhole(back, unique);
      expect(view(back, mixed)).toEqual(view(flow, mixed));
      expect(everyStep(back.nodes).map(({ node, path: at }) => [...at, node.id].join('/')).sort())
        .toEqual(everyStep(flow.nodes).map(({ node, path: at }) => [...at, node.id].join('/')).sort());
      expect(frames(back)).toEqual(frames(flow));
      const spots = (whole: Flow) => Object.fromEntries(everyStep(whole.nodes).map(({ node }) => [node.id, node.position]));
      if (unique) expect(spots(back)).toEqual(spots(flow));
      expect(lists(back)).toEqual(lists(flow));
      expect(filtered(back)).toEqual(filtered(flow));
      expect(commented(back, places)).toEqual(commented(flow, places));
      if (path.length) nested += 1;
    });
    expect(done).toBe(seeds.length);
    expect(nested).toBeGreaterThan(seeds.length / 8);
  }, LIMIT);

  it('an unpacked group keeps every link and value, also where steps of the level have the ids of its steps', () => {
    let renamed = 0;
    let deeper = 0;
    const done = forAll((roll, flow, unique) => {
      const hosts = everyStep(flow.nodes).filter(({ node }) => node.type === 'subgraph');
      if (!hosts.length) return false;
      const { node, path } = roll.pick(hosts);
      const places = placesOf(flow);
      const out = unpack(flow, path, node.id)!;
      expectWhole(out, unique);
      expect(out.lostLinks).toBe(0);
      const level = levelAt(flow, path);
      const mixed = fedFromTwoLevels(level, node, level.inputPorts);
      expect(view(out, mixed)).toEqual(view(flow, mixed));
      // The folder of the subgraph itself is no longer there to be named.
      const filter = flow.nodes.find(found => found.type === 'filter_rows');
      if (filter?.params.value !== `${[...path, node.id].join('/')}/`) expect(filtered(out)).toEqual(filtered(flow));
      const covered = retried(out);
      for (const [uid, steps] of retried(flow)) for (const other of steps) expect(covered.get(uid)!.has(other)).toBe(true);
      expect(commented(out, places)).toEqual(commented(flow, places));
      // Undone and done again, or done by somebody else at the same time, it is the same workflow.
      expect(unpack(flow, path, node.id)).toEqual(out);
      if (path.length) deeper += 1;
      const inner = getInnerWorkflow(node)!.nodes;
      if (inner.some(found => level.nodes.some(other => other.id === found.id && other !== node))) renamed += 1;
    });
    expect(done).toBeGreaterThan(seeds.length / 2);
    expect(deeper).toBeGreaterThan(done / 10);
    expect(renamed).toBeGreaterThan(done / 50);
  }, LIMIT);

  it('a copy is wired inside like its original, has ids of its own at every level, and leaves the original alone', () => {
    const done = forAll((roll, flow, unique) => {
      const picked = pickOn(roll, flow, 1)!;
      const { path } = picked;
      const prefix = viewPrefix(path);
      const shown = deriveView(flow.nodes, flow.edges, path)!;
      const payload = serializeSelection(shown.nodes, shown.edges, picked.ids.map(id => `${prefix}${id}`), { prefix })!;
      const copy = instantiate(payload, { x: 5000, y: 5000 }, { path, taken: idsInUse(flow.nodes) });
      const next = writeViewBack(flow.nodes, flow.edges, path, [...shown.nodes, ...copy.nodes], [...shown.edges, ...copy.edges]);
      expectWhole(next, unique);

      const was = idsInUse(flow.nodes);
      const own = everyStep(copy.nodes.map(node => ({ ...node, id: node.id.slice(prefix.length) })));
      if (unique) for (const { node } of own) expect(was.has(node.id.toLowerCase()), node.id).toBe(false);

      // Alone, the copy is the workflow its nodes would be alone. Its Retry
      // steps list the copies; a step that is not among them keeps its name.
      const alone: Flow = { nodes: payload.nodes, edges: payload.edges };
      const copied: Flow = {
        nodes: copy.nodes.map(node => ({ ...node, id: node.id.slice(prefix.length), parentId: node.parentId?.slice(prefix.length) })),
        edges: copy.edges.map(edge => ({
          ...edge, from: { ...edge.from, node: edge.from.node.slice(prefix.length) }, to: { ...edge.to, node: edge.to.node.slice(prefix.length) },
        })),
      };
      expect(view(copied)).toEqual(view(alone));
      expect(retried(copied)).toEqual(retried(alone));
      expect(Object.keys(frames(copied))).toEqual(Object.keys(frames(alone)));
      const originals = Object.fromEntries(Object.entries(view(next)).map(([uid, steps]) => [uid, steps.slice(0, 1)]));
      expect(originals).toEqual(view(flow));
    });
    expect(done).toBe(seeds.length);
  }, LIMIT);

  it('opened as a template, or with a frame drawn around steps, it is the same work', () => {
    const done = forAll((roll, flow) => {
      const opened = remapTemplateWorkflow({ id: 't', version: '2.0', app: 'bionodulo', name: 'T', description: '', outputs: {}, ...structuredClone(flow) });
      expectWhole(opened, true);
      expect(view(opened)).toEqual(view(flow));
      expect(retried(opened)).toEqual(retried(flow));
      expect(filtered(opened)).toEqual(filtered(flow));

      const { path, ids } = pickOn(roll, flow, 1)!;
      const prefix = viewPrefix(path);
      const shown = deriveView(flow.nodes, flow.edges, path)!;
      const framed = groupAround(shown.nodes, new Set(ids.map(id => `${prefix}${id}`)), () => ({ width: 220, height: 90 }), { id: `${prefix}frame`, title: 'F', color: '#fff' });
      if (!framed) return;
      const next = writeViewBack(flow.nodes, flow.edges, path, framed, shown.edges);
      expect(view(next)).toEqual(view(flow));
      expect(levelAt(next, path).nodes.filter(node => node.parentId === 'frame').length).toBeGreaterThan(0);
    });
    expect(done).toBe(seeds.length);
  }, LIMIT);

  it('steps cut and pasted back with their links are the same steps', () => {
    forAll((roll, flow, unique) => {
      const { path, ids } = pickOn(roll, flow, 1)!;
      const prefix = viewPrefix(path);
      const shown = deriveView(flow.nodes, flow.edges, path)!;
      const gone = new Set(ids.map(id => `${prefix}${id}`));
      const payload = serializeSelection(shown.nodes, shown.edges, gone, { prefix, exact: true })!;
      const boundary = boundaryOfCut(flow, path, gone);
      const cut = writeViewBack(flow.nodes, flow.edges, path, shown.nodes.filter(node => !gone.has(node.id)),
        shown.edges.filter(edge => !gone.has(edge.from.node) && !gone.has(edge.to.node)));
      const after = deriveView(cut.nodes, cut.edges, path)!;
      const made = instantiate(payload, { x: payload.bbox.x, y: payload.bbox.y }, {
        path, taken: idsInUse(cut.nodes), keepIds: true, withIncoming: true, canLink: () => true,
      });
      const pasted = restoreBoundary(
        writeViewBack(cut.nodes, cut.edges, path, [...after.nodes, ...made.nodes], [...after.edges, ...made.edges]), path, boundary, made.idMap,
        (node, input) => inputGathers(node, node && RANDOM_CATALOGUE[node.type], input),
      );
      expect(made.unlinked).toBe(0);
      expectWhole(pasted, unique);
      // Of a port and a link into one input for one value, in an old file, the paste brings the link back and says so.
      if (pasted.missing) return;
      if (!unique) return;
      expect([...made.idMap]).toEqual(ids.length ? [...made.idMap.keys()].map(id => [id, `${prefix}${id}`]) : []);
      expect(lists(pasted)).toEqual(lists(flow));
      expect(filtered(pasted)).toEqual(filtered(flow));
      const places = placesOf(flow);
      expect(commented(pasted, places)).toEqual([...places.keys()].map(uid => [uid, uid]));
      // Links from the cut steps to others are not part of a cut; the ones into them and among them are.
      const own = new Set(everyStep(payload.nodes).map(({ node }) => node.params.uid));
      const [now, then] = [view(pasted), view(flow)];
      for (const uid of own) if (uid && then[uid as number]) expect(now[uid as number]).toEqual(then[uid as number]);
    });
  }, LIMIT);
});
