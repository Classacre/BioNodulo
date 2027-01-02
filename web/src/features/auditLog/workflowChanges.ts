// What a save changed in a workflow, for the audit log: which steps, by name,
// and how many links. The VALUE of a setting is never in it: one can be a
// password or say something about a patient.
//
// The website has the same function for the workflows in the cloud. The rules
// are the table workflowChanges.cases.json, which is the same file in both; a
// new rule is a new case there.

import { stableJson } from '../../utils/stableJson';

export interface StepRef {
  id: string;
  type: string;
  /** The person's own title of the step; not one that is the name of a file. */
  title?: string;
}

export interface ChangedStep extends StepRef {
  /** The names of the settings that differ. */
  params: string[];
  renamed?: true;
  /** Muted or bypassed, or no longer. */
  state?: true;
}

export interface WorkflowChanges {
  added: StepRef[];
  removed: StepRef[];
  changed: ChangedStep[];
  linksAdded: number;
  linksRemoved: number;
  /** Steps that only got another place, size or frame. */
  moved: number;
  /** The name and the description of the workflow. */
  renamed?: true;
  described?: true;
  /** Anything else in the document. */
  other?: true;
  /** How many entries the three lists leave out. */
  more?: number;
}

type Fields = Record<string, unknown>;

/** How many entries a list holds, and how long a text in it is: a row of the log stays small whatever the document holds. */
const LISTED = 40;
const TITLE_LENGTH = 80;
const ID_LENGTH = 200;

/** Without half of a character that takes two, which the website's database refuses. */
const cut = (text: string, length: number) => text.slice(0, length).replace(/[\uD800-\uDBFF]$/, '');

const isFields = (value: unknown): value is Fields => typeof value === 'object' && value !== null && !Array.isArray(value);
const fieldsOf = (value: unknown): Fields => (isFields(value) ? value : {});
const listOf = (value: unknown): Fields[] => (Array.isArray(value) ? value.filter(isFields) : []);
const textOf = (value: unknown) => (typeof value === 'string' ? value : '');

/** By value. A field that is missing is not one that holds null, which stableJson writes alike. */
const same = (a: unknown, b: unknown) => a === b || (a !== undefined && b !== undefined && stableJson(a) === stableJson(b));

/** The fields that say something. Outside the settings a field that is missing, off or empty means the same. */
function filled(fields: Fields): Fields {
  return Object.fromEntries(Object.entries(fields).filter(([, value]) => (
    value !== undefined && value !== null && value !== false && value !== ''
    && (typeof value !== 'object' || Object.keys(value).length > 0))));
}

function stepsById(document: Fields): Map<string, Fields> {
  return new Map(listOf(document.nodes)
    .filter(({ id }) => (typeof id === 'string' && id !== '') || typeof id === 'number')
    .map(node => [String(node.id), node]));
}

const titleOf = (node: Fields) => textOf(fieldsOf(node.ui).title).trim();

/**
 * The editor titles an Input File step with the name of its file, which can
 * name a patient, and the title stays when the file is replaced: such a title
 * is no one's own.
 */
const isFileName = (node: Fields, title: string) => node.type === 'input_file' && /\.\w{1,10}$/.test(title);

function stepRef([id, node]: [string, Fields]): StepRef {
  const whole = titleOf(node);
  const title = isFileName(node, whole) ? '' : cut(whole, TITLE_LENGTH);
  return { id: cut(id, ID_LENGTH), type: cut(textOf(node.type), ID_LENGTH), ...(title && { title }) };
}

/** The parts of a step beside its settings and its title, each to compare as a whole. */
function partsOf(node: Fields) {
  // Not compared: the entry of the node catalogue the editor stores with a step, and how far its settings are opened.
  const { id: _id, type: _type, params: _params, node_info: _info, position, parentId, ui, meta, ...rest } = node;
  const { title: _title, paramsExpanded: _view, muted, bypassed, width, height, ...look } = fieldsOf(ui);
  // Templates carry the two flags in `meta`; the engine reads both places.
  const { muted: mutedInMeta, bypassed: bypassedInMeta, ...metaRest } = fieldsOf(meta);
  return {
    state: [Boolean(muted || mutedInMeta), Boolean(bypassed || bypassedInMeta)],
    place: filled({ position, parentId, width, height }),
    rest: filled({ ...rest, ui: filled(look), meta: filled(metaRest) }),
  };
}

function settingsChanged(before: Fields, after: Fields): string[] {
  const was = fieldsOf(before.params);
  const is = fieldsOf(after.params);
  return [...new Set([...Object.keys(was), ...Object.keys(is)])].filter(name => (
    // What a subgraph holds is a workflow, in which the same things do not count.
    name === 'workflow' && after.type === 'subgraph' && isFields(was[name]) && isFields(is[name])
      ? compare(was[name], is[name]) !== null
      : !same(was[name], is[name])
  )).sort();
}

/**
 * The links by their ends, those into one input in the order in which a run
 * takes their values. A link in another form, which a program can write, by
 * all it says but its id; it names no input to have an order in.
 */
function linkKeys(document: Fields): Set<string> {
  const last = new Map<string, number>();
  const links = listOf(document.edges).map(({ id: _id, ...link }) => {
    const [from, to] = [fieldsOf(link.from), fieldsOf(link.to)];
    if (!from.node || !to.node) {
      const key = stableJson(link);
      return { key, input: key, place: 0 };
    }
    const input = stableJson([to.node, to.input]);
    // As inLinkOrder does: one without a place of its own comes behind those listed before it.
    const before = last.get(input) ?? -1;
    const place = typeof link.order === 'number' ? link.order : before + 1;
    last.set(input, Math.max(before, place));
    return { key: stableJson([from.node, from.output, to.node, to.input]), input, place };
  });
  links.sort((a, b) => (a.input === b.input ? a.place - b.place : a.input < b.input ? -1 : 1));
  return new Set(links.map(({ key }) => key));
}

/** Whether an entry says nothing at all. */
export function isEmpty({ added, removed, changed, linksAdded, linksRemoved, moved, ...marks }: WorkflowChanges): boolean {
  return added.length + removed.length + changed.length + linksAdded + linksRemoved + moved === 0 && Object.keys(marks).length === 0;
}

/** The three lists cut to what a row of the log holds, with how many entries that leaves out. */
export function cutLists(changes: WorkflowChanges): WorkflowChanges {
  const { added, removed, changed } = changes;
  const more = [added, removed, changed].reduce((sum, list) => sum + Math.max(0, list.length - LISTED), changes.more ?? 0);
  return {
    ...changes, added: added.slice(0, LISTED), removed: removed.slice(0, LISTED), changed: changed.slice(0, LISTED),
    ...(more > 0 && { more }),
  };
}

function compare(before: Fields, after: Fields): WorkflowChanges | null {
  const {
    id: _idWas, version: _versionWas, app: _appWas, name: nameWas, description: describedWas,
    nodes: _nodesWas, edges: _edgesWas, ...restWas
  } = before;
  const { id: _id, version: _version, app: _app, name, description, nodes: _nodes, edges: _edges, ...rest } = after;
  const stepsWere = stepsById(before);
  const steps = stepsById(after);
  // Another type under the same id is another step.
  const isIn = (others: ReadonlyMap<string, Fields>) => ([id, node]: [string, Fields]) => {
    const other = others.get(id);
    return other !== undefined && textOf(other.type) === textOf(node.type);
  };

  const changed: ChangedStep[] = [];
  let moved = 0;
  let other = !same(filled(restWas), filled(rest));
  for (const step of [...steps].filter(isIn(stepsWere))) {
    const [id, node] = step;
    const nodeWas = stepsWere.get(id)!;
    const [partsWere, parts] = [partsOf(nodeWas), partsOf(node)];
    const params = settingsChanged(nodeWas, node);
    const renamed = titleOf(nodeWas) !== titleOf(node);
    const state = !same(partsWere.state, parts.state);
    if (params.length > 0 || renamed || state) {
      changed.push({
        ...stepRef(step),
        params: params.slice(0, LISTED).map(param => cut(param, TITLE_LENGTH)),
        ...(renamed && { renamed }),
        ...(state && { state }),
      });
    } else if (!same(partsWere.place, parts.place)) moved += 1;
    other ||= !same(partsWere.rest, parts.rest);
  }

  const linksWere = linkKeys(before);
  const links = linkKeys(after);
  const stayed = [...links].filter(link => linksWere.has(link));
  other ||= !same(stayed, [...linksWere].filter(link => links.has(link)));
  const changes: WorkflowChanges = {
    added: [...steps].filter(step => !isIn(stepsWere)(step)).map(stepRef),
    removed: [...stepsWere].filter(step => !isIn(steps)(step)).map(stepRef),
    changed,
    linksAdded: links.size - stayed.length,
    linksRemoved: linksWere.size - stayed.length,
    moved,
    ...(textOf(nameWas) !== textOf(name) && { renamed: true }),
    ...(textOf(describedWas) !== textOf(description) && { described: true }),
    ...(other && { other }),
  };
  return isEmpty(changes) ? null : cutLists(changes);
}

/** What differs between two workflow documents, `{ name, description, nodes, edges, ... }`; null when nothing does. Never throws. */
export function workflowChanges(before: unknown, after: unknown): WorkflowChanges | null {
  if (before === after) return null;
  try {
    return compare(fieldsOf(before), fieldsOf(after));
  } catch {
    // Nested deeper than the stack goes: a document nobody drew, of which only the change is worth a row.
    return { added: [], removed: [], changed: [], linksAdded: 0, linksRemoved: 0, moved: 0, other: true };
  }
}
