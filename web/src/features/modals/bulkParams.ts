// What the bulk parameter dialog offers for a selection of nodes, and what a
// text typed there means for each of them. The type of a value is the declared
// input of the node it goes to, never what another node of the selection
// happens to hold, and it is read as the node's own field reads it
// (ParamControl): an emptied number is unset, a choice is the option it names,
// and a text that is no value of the input is an error, not a guess. Nodes
// that declare the same name differently each get their own type.
import { nodeMeta } from '../../components/canvas/model/toGraphNode';
import type { FieldError } from '../../components/canvas/paramField';
import type { InputSpec, ObjectInfo, WorkflowNode } from '../../types';
import { gathersLinks } from '../../utils/inputLinks';
import { chosenValue, getInteractiveWidgetEntries, parseJsonWidgetValue } from '../../utils/nodeLayout';
import { isBlankValue, validateNumber } from '../../utils/paramValidation';
import { nodeTitleOf } from '../issues/graphChecks';

export type BulkError = FieldError | 'not-a-boolean' | 'not-a-choice';

/** One shared parameter on one node of the selection. */
export interface BulkField {
  nodeId: string;
  title: string;
  /** The declared input; undefined where the catalogue does not know it. */
  spec: InputSpec | undefined;
  optional: boolean;
  /** The value in effect: the stored one, else the declared default. */
  current: unknown;
  /** The stored value here, else on another node: all there is to tell the type of an input nobody declared. */
  sample: unknown;
}

export interface BulkParam {
  key: string;
  fields: BulkField[];
}

export type TypedValue = { value: unknown } | { error: BulkError };

// What a subgraph node keeps under params is the subgraph itself.
const SUBGRAPH_PARTS: ReadonlySet<string> = new Set(['workflow', 'input_ports', 'output_ports']);

/**
 * The parameters every node has, by name: those it stores and those it shows a
 * field for, so a value that is unset on some or all of them can be set.
 */
export function sharedParams(nodes: readonly WorkflowNode[], objectInfo: ObjectInfo): BulkParam[] {
  const selected = nodes.map(node => {
    const meta = nodeMeta(node, objectInfo);
    const params = node.params ?? {};
    const keys = new Set([...Object.keys(params), ...getInteractiveWidgetEntries(meta, params).map(entry => entry.key)]);
    if (node.type === 'subgraph') SUBGRAPH_PARTS.forEach(part => keys.delete(part));
    return { node, meta, params, keys };
  });
  if (selected.length === 0) return [];
  const shared = [...selected[0].keys].filter(key => selected.every(({ keys }) => keys.has(key))).sort();
  return shared.map(key => {
    const anyStored = selected.map(({ params }) => params[key]).find(value => value !== undefined && value !== null);
    return {
      key,
      fields: selected.map(({ node, meta, params }) => {
        const inputs = meta?.input_types;
        const spec = inputs?.required?.[key] ?? inputs?.optional?.[key] ?? inputs?.hidden?.[key];
        return {
          nodeId: node.id,
          title: nodeTitleOf(node, meta),
          spec,
          optional: !inputs?.required?.[key],
          current: params[key] ?? spec?.default,
          sample: params[key] ?? anyStored,
        };
      }),
    };
  });
}

function booleanValue(text: string): TypedValue {
  const word = text.trim().toLowerCase();
  if (!word) return { value: undefined };
  if (word === 'true' || word === '1') return { value: true };
  if (word === 'false' || word === '0') return { value: false };
  return { error: 'not-a-boolean' };
}

function jsonValue(text: string): TypedValue {
  try {
    return { value: parseJsonWidgetValue(text) };
  } catch {
    return { error: 'invalid-json' };
  }
}

/**
 * The options a text names for an input that takes several of them: one name,
 * names between commas, or the JSON list the field shows. Always a list, as
 * the catalogue gives their defaults; "[]" is none of them.
 */
function chosenValues(spec: InputSpec, text: string): TypedValue {
  if (isBlankValue(text)) return { value: undefined };
  // An option may hold a comma itself, so the whole text goes first.
  const one = chosenValue(spec, text.trim());
  if (one !== undefined) return { value: [one] };
  let names: unknown[] = text.split(/[,\n]/).map(name => name.trim()).filter(Boolean);
  if (/^\s*\[/.test(text)) {
    const typed = jsonValue(text);
    if ('error' in typed) return typed;
    names = typed.value as unknown[];
  } else if (names.length === 0) return { error: 'not-a-choice' };
  const chosen = names.map(name => (typeof name === 'object' ? undefined : chosenValue(spec, String(name))));
  return chosen.includes(undefined) ? { error: 'not-a-choice' } : { value: chosen };
}

/** What `text` is as a value of this field, or why it is none. An undefined value leaves the parameter unset. */
export function typedValue({ spec, optional, sample }: BulkField, text: string): TypedValue {
  const stored = { number: 'FLOAT', boolean: 'BOOLEAN' }[typeof sample as string];
  // An input that takes anything keeps a number a number and a yes/no a yes/no; any other text is a value of it too.
  if (spec?.type === '*' && stored) {
    const typed = stored === 'BOOLEAN' ? booleanValue(text) : validateNumber(text, { type: stored });
    return 'error' in typed ? { value: text } : typed;
  }
  const type = spec?.type ?? stored;
  if (type === 'BOOLEAN') return booleanValue(text);
  if (spec?.options?.length) {
    if (gathersLinks(spec)) return chosenValues(spec, text);
    // An option can be a blank itself (a separator), so the text as typed goes first.
    const value = chosenValue(spec, text) ?? chosenValue(spec, text.trim());
    return value === undefined && !isBlankValue(text) ? { error: 'not-a-choice' } : { value };
  }
  if (type === 'INT' || type === 'FLOAT') return validateNumber(text, { ...spec, type });
  if (type === 'JSON') return optional && isBlankValue(text) ? { value: undefined } : jsonValue(text);
  // Outside a text input, a list or an object is shown as JSON and stays one; a single path may take the place of a list.
  if (type !== 'STRING' && typeof sample === 'object' && sample !== null) {
    if (isBlankValue(text)) return { value: undefined };
    if (/^\s*[[{]/.test(text)) return jsonValue(text);
  }
  return { value: text === '' && optional && spec && spec.default !== '' ? undefined : text };
}
