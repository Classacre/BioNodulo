// What a text given for a parameter outside its own field means: typed in the
// bulk parameter dialog for a selection of nodes, or read from a cell of a
// sample sheet. The type of a value is the declared input of the node it goes
// to, never what that node or another one happens to hold, and it is read as
// the node's own field reads it (ParamControl): an emptied number is unset, a
// choice is the option it names, and a text that is no value of the input is
// an error, not a guess. Nodes that declare the same name differently each get
// their own type. A parameter that a link feeds is left out: the run uses the
// link, so a value given here would be ignored without a word.
import type { TFunction } from 'i18next';
import { nodeMeta } from '../../components/canvas/model/toGraphNode';
import { fieldErrorText, type FieldError } from '../../components/canvas/paramField';
import type { InputSpec, NodeMetadata, ObjectInfo, WorkflowEdge, WorkflowNode } from '../../types';
import { gathersLinks } from '../../utils/inputLinks';
import { takesFreeText } from '../../utils/nodeInputVisibility';
import { chosenValue, getInteractiveWidgetEntries, namesIn, parseJsonWidgetValue } from '../../utils/nodeLayout';
import { isBlankValue, validateNumber } from '../../utils/paramValidation';
import type { LevelGraph } from '../../utils/subgraphView';
import { nodeTitleOf } from '../issues/graphChecks';
import '../../i18n/locales/en-surfaces/paramBulk';

export type BulkError = FieldError | 'not-a-boolean' | 'not-a-choice';

/** One parameter of one node. */
export interface BulkField {
  key: string;
  nodeId: string;
  title: string;
  /** The declared input; undefined where the catalogue does not know it. */
  spec: InputSpec | undefined;
  optional: boolean;
  /** The value in effect: the stored one, else the declared default. */
  current: unknown;
  /** The stored value here, else on another node: all there is to tell the type of an input nobody declared. */
  sample: unknown;
  /** The node's catalogue entry and stored values: what an input takes can depend on another one. */
  meta: NodeMetadata | null;
  params: Record<string, unknown>;
}

export interface BulkParam {
  key: string;
  /** The nodes a value can be given on. */
  fields: BulkField[];
  /** The titles of the nodes where a link feeds the parameter. */
  linked: string[];
}

export type TypedValue = { value: unknown } | { error: BulkError };

// What a subgraph node keeps under params is the subgraph itself.
const SUBGRAPH_PARTS: ReadonlySet<string> = new Set(['workflow', 'input_ports', 'output_ports']);

const inputKey = (nodeId: string, input: string) => `${nodeId}\u0000${input}`;

/** The inputs of a level that a link feeds, a link from the outside of a group included. */
export function linkedInputs(level: { edges: readonly WorkflowEdge[] } & Partial<Pick<LevelGraph, 'inputPorts'>>): ReadonlySet<string> {
  return new Set([
    ...level.edges.map(({ to }) => inputKey(to.node, to.input)),
    ...(level.inputPorts ?? []).map(port => inputKey(port.innerNodeId, port.innerSlot)),
  ]);
}

export const isLinked = (linked: ReadonlySet<string>, node: WorkflowNode, key: string) => linked.has(inputKey(node.id, key));

/**
 * The parameters of a node a value can be given for: those it stores and those
 * it shows a field for, so that one that is unset can be set.
 */
export function paramKeys(node: WorkflowNode, objectInfo: ObjectInfo): Set<string> {
  const params = node.params ?? {};
  const shown = getInteractiveWidgetEntries(nodeMeta(node, objectInfo), params).map(entry => entry.key);
  const keys = new Set([...Object.keys(params), ...shown]);
  if (node.type === 'subgraph') SUBGRAPH_PARTS.forEach(part => keys.delete(part));
  return keys;
}

/** One parameter of a node, as its catalogue entry declares it. `elsewhere` is what another node stores for it. */
export function fieldOf(node: WorkflowNode, key: string, objectInfo: ObjectInfo, elsewhere?: unknown): BulkField {
  const meta = nodeMeta(node, objectInfo);
  const params = node.params ?? {};
  const inputs = meta?.input_types;
  const spec = inputs?.required?.[key] ?? inputs?.optional?.[key] ?? inputs?.hidden?.[key];
  return {
    key,
    nodeId: node.id,
    title: nodeTitleOf(node, meta),
    spec,
    optional: !inputs?.required?.[key],
    current: params[key] ?? spec?.default,
    sample: params[key] ?? elsewhere,
    meta,
    params,
  };
}

/** The parameters every node has, by name, save those that a link feeds on all of them. */
export function sharedParams(nodes: readonly WorkflowNode[], objectInfo: ObjectInfo, linked: ReadonlySet<string>): BulkParam[] {
  const [first, ...others] = nodes.map(node => paramKeys(node, objectInfo));
  if (!first) return [];
  const shared = [...first].filter(key => others.every(keys => keys.has(key))).sort();
  return shared.map(key => {
    const anyStored = nodes.map(node => node.params?.[key]).find(value => value !== undefined && value !== null);
    const fields = nodes.map(node => ({ field: fieldOf(node, key, objectInfo, anyStored), fed: isLinked(linked, node, key) }));
    return {
      key,
      fields: fields.filter(({ fed }) => !fed).map(({ field }) => field),
      linked: fields.filter(({ fed }) => fed).map(({ field }) => field.title),
    };
  }).filter(({ fields }) => fields.length > 0);
}

function booleanValue(text: string): TypedValue {
  const word = text.trim().toLowerCase();
  if (!word) return { value: undefined };
  if (word === 'true' || word === '1' || word === 'yes') return { value: true };
  if (word === 'false' || word === '0' || word === 'no') return { value: false };
  return { error: 'not-a-boolean' };
}

function jsonValue(text: string): TypedValue {
  try {
    return { value: parseJsonWidgetValue(text) };
  } catch {
    return { error: 'invalid-json' };
  }
}

/** Whether a text gives a list as the field shows it, not one value. */
const isList = (text: string) => /^\s*\[/.test(text);

/** The numbers of a JSON list, for an input that takes several. */
function numberValues(spec: InputSpec, text: string): TypedValue {
  const typed = jsonValue(text);
  if ('error' in typed) return typed;
  const checks = (typed.value as unknown[]).map(item => validateNumber(JSON.stringify(item), spec));
  return checks.find(check => 'error' in check) ?? { value: checks.map(check => 'value' in check && check.value) };
}

/**
 * The options a text names for an input that takes several of them: one name,
 * names between commas, or the JSON list the field shows. Always a list, as
 * the catalogue gives their defaults; "[]" is none of them. With `free` a name
 * need not be an option.
 */
function chosenValues(spec: InputSpec, text: string, free: boolean): TypedValue {
  if (isBlankValue(text)) return { value: undefined };
  // An option may hold a comma itself, so the whole text goes first.
  const one = chosenValue(spec, text.trim());
  if (one !== undefined) return { value: [one] };
  let names: unknown[] = namesIn(text);
  if (isList(text)) {
    const typed = jsonValue(text);
    if ('error' in typed) return typed;
    names = typed.value as unknown[];
  } else if (names.length === 0) return { error: 'not-a-choice' };
  const chosen = names.map(name => (
    typeof name === 'object' ? undefined : chosenValue(spec, String(name)) ?? (free ? String(name) : undefined)));
  return chosen.includes(undefined) ? { error: 'not-a-choice' } : { value: chosen };
}

/**
 * What `text` is as a value of this field, or why it is none. An undefined
 * value leaves the parameter unset. `alongside` holds the other values the node
 * gets in the same edit.
 */
export function typedValue(field: BulkField, text: string, alongside: Record<string, unknown> = {}): TypedValue {
  const { spec, optional, sample } = field;
  const stored = { number: 'FLOAT', boolean: 'BOOLEAN' }[typeof sample as string];
  // An input that takes anything keeps a number a number and a yes/no a yes/no; any other text is a value of it too.
  if (spec?.type === '*' && stored) {
    const typed = stored === 'BOOLEAN' ? booleanValue(text) : validateNumber(text, { type: stored });
    return 'error' in typed ? { value: text } : typed;
  }
  const type = spec?.type ?? stored;
  if (type === 'BOOLEAN') return booleanValue(text);
  if (spec?.options?.length) {
    const free = takesFreeText(spec, field.meta, { ...field.params, ...alongside });
    if (gathersLinks(spec)) return chosenValues(spec, text, free);
    // An option can be a blank itself (a separator), so the text as typed goes first.
    const value = chosenValue(spec, text) ?? chosenValue(spec, text.trim());
    if (value !== undefined || isBlankValue(text)) return { value };
    if (!free) return { error: 'not-a-choice' };
  }
  if (type === 'INT' || type === 'FLOAT') {
    return spec && gathersLinks(spec) && isList(text) ? numberValues(spec, text) : validateNumber(text, { ...spec, type });
  }
  if (type === 'JSON') return optional && isBlankValue(text) ? { value: undefined } : jsonValue(text);
  // Outside a text input, a list or an object is shown as JSON and stays one; a single path may take the place of a list.
  if (type !== 'STRING' && typeof sample === 'object' && sample !== null) {
    if (isBlankValue(text)) return { value: undefined };
    if (/^\s*[[{]/.test(text)) return jsonValue(text);
  }
  // A step does not take a list apart that comes to it as one text.
  if (gathersLinks(spec) && isList(text)) return jsonValue(text);
  return { value: text === '' && optional && spec && spec.default !== '' ? undefined : text };
}

/** What the texts given for one node in one edit are, each read with the values of the others in place. */
export function typedTogether(given: readonly { field: BulkField; text: string }[]): TypedValue[] {
  const alongside = Object.fromEntries(given.flatMap(({ field, text }) => {
    const typed = typedValue(field, text);
    return 'error' in typed ? [] : [[field.key, typed.value]];
  }));
  return given.map(({ field, text }) => typedValue(field, text, alongside));
}

/** A reason names at most this many choices of a list. */
const NAMED_CHOICES = 8;

/** Why a text is no value of an input, in words. */
export function typedErrorText(t: TFunction, error: BulkError, spec: InputSpec | undefined): string {
  if (error === 'not-a-boolean') return t('paramBulk.notABoolean');
  if (error === 'not-a-choice') {
    const choices = (spec?.options ?? []).map(String).filter(option => option.trim() !== '');
    const named = choices.slice(0, NAMED_CHOICES).join(', ');
    const options = choices.length > NAMED_CHOICES ? `${named}, ...` : named;
    return t(gathersLinks(spec) ? 'paramBulk.notChoices' : 'paramBulk.notAChoice', { options });
  }
  return fieldErrorText(t, error, spec ?? {});
}
