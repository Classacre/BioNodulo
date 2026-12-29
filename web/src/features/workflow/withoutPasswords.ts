// A workflow as it may leave the app: in an exported picture, a JSON file or a
// share address, without the passwords and keys that were typed into it. In the
// place of each stands ***, the form the copies of a workflow among a run's
// results have too (workflow_for_result in bionodulo/workflow/workflow_file.py):
// the check before a run refuses it there, so the person who opens the workflow
// is asked for the value. The open workflow itself is never changed.
//
// What is a password is decided by the catalogue, which marks its inputs, and by
// the name (utils/redaction) where the catalogue says nothing. Left as they are,
// because they are none: credential://name, {{name}}, an empty field, a yes or
// no, the name of a stored secret, and the default that everybody can read in
// the catalogue. Loaded on first use.

import { STORED_SECRET_NAME_PARAMETERS, STORED_SECRET_NAME_PATTERN } from '@bionodulo/contract';
import i18n from '../../i18n';
import type { InputSpec, NodeMetadata, ObjectInfo, Workflow, WorkflowNode } from '../../types';
import { isNodeInputVisible } from '../../utils/nodeInputVisibility';
import { paramLabel } from '../../utils/paramLabels';
import { holdsMembers, isSecretKey, parseContainer, REDACTED } from '../../utils/redaction';
import { getInnerWorkflow, getSubgraphPorts } from '../../utils/subgraphView';
import { nodeTitleOf } from '../issues/graphChecks';

type Values = Record<string, unknown>;

/** Where a node holds its values; an importer may write them under the other two. */
const VALUE_KEYS: ReadonlySet<string> = new Set(['params', 'inputs', 'widgets']);
/** What describes inputs and outputs by their names, and holds nothing that was typed. */
const SCHEMA_KEYS: ReadonlySet<string> = new Set(['node_info', 'outputs']);
/** What a subgraph node holds beside its values. */
const SUBGRAPH_STRUCTURE: ReadonlySet<string> = new Set(['workflow', 'input_ports', 'output_ports']);
const STORED_NAMES: Readonly<Record<string, readonly string[]>> = STORED_SECRET_NAME_PARAMETERS;
const STORED_NAME = new RegExp(`^(?:${STORED_SECRET_NAME_PATTERN})$`);

// Only {{name}} or credential://name, also behind the word an authorization header begins with.
const REFERENCE = /^\s*(?:(?:basic|bearer|token|apikey|api-key|key)\s+)?(?:\{\{[^{}]*\}\}|credential:\/\/[^\s'"]+)\s*$/i;
const PARAMETER = /\{\{\s*([^{}]*?)\s*\}\}/g;
// One line of a list of headers or query parameters that is no JSON: "Authorization: Bearer x", "api_key=x".
const MEMBER_LINE = /^\s*["']?([A-Za-z0-9_.-]+)["']?[ \t]*[:=](.*)$/;
const ADDRESS = /^(\s*[A-Za-z][A-Za-z0-9+.-]{1,15}:\/\/)(?:([^\s/?#]*)@)?([^\s?#]*)(\?[^\s#]*)?(#\S*)?(\s*)$/;
const SIGNATURE = /(?:^|[-_])sig(?:nature)?$/i;

const isRecord = (value: unknown): value is Values => typeof value === 'object' && value !== null && !Array.isArray(value);
const own = <T>(record: Record<string, T> | undefined, key: string): T | undefined => (
  record && Object.prototype.hasOwnProperty.call(record, key) ? record[key] : undefined
);
const isNothing = (value: unknown): boolean => value === '' || value === null || value === undefined || typeof value === 'boolean';
const sameValue = (a: unknown, b: unknown): boolean => JSON.stringify(a) === JSON.stringify(b);

function specOf(meta: NodeMetadata | null | undefined, key: string): InputSpec | undefined {
  const inputs = meta?.input_types;
  return own(inputs?.required, key) ?? own(inputs?.optional, key) ?? own(inputs?.hidden, key);
}

/** The text inside a password's place that is none: nothing, a reference, or what was taken out before. */
const isNoPassword = (value: unknown): boolean => isNothing(value) || (typeof value === 'string' && REFERENCE.test(value));

/** What a type is called in such a description, so that a password written there is not taken for one (_is_a_type_name on the backend). */
const TYPE_NAMES = /^\s*(?:\*|[A-Z][A-Z0-9_]*|[A-Z]?[a-z]+(?:_[a-z]+)*)(?:\s*[|,]\s*(?:\*|[A-Z][A-Z0-9_]*|[A-Z]?[a-z]+(?:_[a-z]+)*))*\s*$/;
const isTypeName = (value: unknown): boolean => typeof value === 'string' && value.length <= 32 && TYPE_NAMES.test(value) && !/^A[KS]IA/.test(value);

interface Visitor {
  /** Given each password, *** included; what it answers stands there instead. */
  password: (value: unknown) => unknown;
  /** Given what stands in a password's place, for the parameters it names. */
  place: (value: unknown) => void;
}

/** The value of a password's place: whole, or in the {"type", "value"} form an importer writes. */
function replaceWhole(value: unknown, visit: Visitor): unknown {
  visit.place(value);
  if (isNoPassword(value)) return value;
  // The description of an input's type, without a value or beside a harmless one.
  if (isRecord(value) && Object.keys(value).every(key => key === 'type' || key === 'value') && isNoPassword(value.value)
    && (value.type === undefined || isTypeName(value.type))) return value;
  return visit.password(value);
}

/** An address with a password in its user info or its query, which loses only that part, as on the backend. */
function replaceInAddress(text: string, visit: Visitor): string {
  const [, scheme, user, place, query, fragment = '', end] = ADDRESS.exec(text) ?? [];
  if (scheme === undefined || /^\s*credential:/i.test(scheme)) return text;
  // "name:password", or a token alone; the name alone is what ssh, ftp and s3 addresses begin with.
  const typed = (user ?? '').replace(PARAMETER, '');
  const holdsPassword = /:./.test(typed) || (/^\s*https?:/i.test(scheme) && typed !== '' && !typed.includes(':'));
  const secretQuery = (query ?? '').slice(1).split('&').some(member => {
    const [name, ...rest] = member.split('=');
    return (isSecretKey(name) || SIGNATURE.test(name)) && !isNoPassword(rest.join('='));
  });
  const masked = (part: string) => (visit.password(part) === part ? part : REDACTED);
  if (user?.includes(':')) visit.place(user.slice(user.indexOf(':')));
  if (!holdsPassword && !secretQuery && user !== REDACTED && query !== `?${REDACTED}`) return text;
  const newUser = holdsPassword || user === REDACTED ? masked(user ?? '') : user;
  const newQuery = secretQuery || query === `?${REDACTED}` ? `?${masked((query ?? '').slice(1))}` : query ?? '';
  return `${scheme}${newUser === undefined ? '' : `${newUser}@`}${place}${newQuery}${fragment}${end}`;
}

/** The members of an object or a list at any depth that hold a password by their name, or by the name beside them ({"name": "API_KEY", "value": "x"}). */
function replaceMembers(value: unknown, visit: Visitor, name = ''): unknown {
  if (isSecretKey(name)) return replaceWhole(value, visit);
  if (typeof value === 'string') return replaceInText(name, value, visit, false);
  if (Array.isArray(value)) return value.map(item => replaceMembers(item, visit, name));
  if (!isRecord(value)) return value;
  const named = Object.entries(value).some(([key, item]) => /^(?:name|key)$/i.test(key) && typeof item === 'string' && isSecretKey(item));
  return Object.fromEntries(Object.entries(value).map(([key, item]) => {
    if (named && /^value$/i.test(key)) return [key, replaceWhole(item, visit)];
    // The pair is named here, not opened: {"key": "OPENAI_API_KEY", ...}.
    if (named && /^(?:name|key)$/i.test(key)) return [key, item];
    return [key, replaceMembers(item, visit, key)];
  }));
}

/** A text that is no password as a whole: JSON (where the input takes it), a list of headers, or an address. */
function replaceInText(name: string, text: string, visit: Visitor, takesJson: boolean): unknown {
  if (holdsMembers(name) || takesJson) {
    const members = parseContainer(text);
    if (members) {
      const without = replaceMembers(members, visit);
      return sameValue(without, members) ? text : JSON.stringify(without);
    }
  }
  if (holdsMembers(name)) {
    const secret = text.split(/\r?\n|[&;,]/).flatMap(line => {
      const [, member, value] = MEMBER_LINE.exec(line) ?? [];
      return member !== undefined && isSecretKey(member) ? [value] : [];
    });
    secret.forEach(visit.place);
    return text === REDACTED || !secret.every(isNoPassword) ? visit.password(text) : text;
  }
  return replaceInAddress(text, visit);
}

/**
 * Walks through every place of `workflow` where something was typed and puts
 * there what `replace` answers for each password, with the place as a person
 * finds it: the step's title, after those of the subgraphs around it, and the
 * field's label.
 */
function mapPasswords(workflow: Workflow, objectInfo: ObjectInfo, replace: (value: unknown, place: string) => unknown): Workflow {
  /** Whether the input `key` of `node` takes a password, also through a port of a subgraph. */
  const isPasswordInput = (node: Partial<WorkflowNode>, key: string): boolean => {
    const type = String(node.type ?? '');
    if (type === 'subgraph') {
      const port = getSubgraphPorts(node as WorkflowNode, 'input_ports').find(candidate => candidate.name === key);
      const target = port && getInnerWorkflow(node as WorkflowNode)?.nodes.find(inner => inner.id === port.innerNodeId);
      return isSecretKey(key) || Boolean(port && target && isPasswordInput(target, port.innerSlot));
    }
    const listed = specOf(own(objectInfo, type), key);
    // The catalogue leaves an input that takes anything unmarked, whatever its name says.
    if (listed) return Boolean(listed.password) || (isSecretKey(key) && listed.password === undefined && ['ANY', '*'].includes(String(listed.type)));
    // A step that is not installed here: what the file says of it may only add to the rule.
    return isSecretKey(key) || Boolean(specOf(node.node_info, key)?.password);
  };

  const readLevel = (level: Values, around: readonly string[]): Values => {
    // The parameters that a password's place names: they hold it, whatever they are called.
    const named = new Set<string>();
    const noteNames = (value: unknown) => {
      for (const [, name] of (typeof value === 'string' ? value : JSON.stringify(value) ?? '').matchAll(PARAMETER)) named.add(name);
    };

    const readValues = (node: Partial<WorkflowNode>, titles: readonly string[], values: Values): Values => {
      const type = String(node.type ?? '');
      const meta = own(objectInfo, type) ?? node.node_info;
      return Object.fromEntries(Object.entries(values).flatMap(([key, value]): [string, unknown][] => {
        const read = readValue(key, value);
        // A field the step does not show with its other settings, such as the password of another way to sign in, is
        // not used and could not be filled in again: the password goes, and nothing asks for it.
        const spec = specOf(meta, key);
        return read === REDACTED && value !== REDACTED && spec && !isNodeInputVisible(key, spec, meta, node.params ?? {}) ? [] : [[key, read]];
      }));

      function readValue(key: string, value: unknown): unknown {
        if (type === 'subgraph' && SUBGRAPH_STRUCTURE.has(key)) return isRecord(value) ? readLevel(value, titles) : value;
        const spec = specOf(meta, key);
        const place = `${titles.join(' / ')}: ${paramLabel(key, spec)}`;
        const here: Visitor = { password: found => replace(found, place), place: noteNames };
        if (isPasswordInput(node, key)) {
          if (spec?.default !== undefined && sameValue(value, spec.default)) return value;
          if (own(STORED_NAMES, type)?.includes(key) && typeof value === 'string' && STORED_NAME.test(value)) return value;
          return replaceWhole(value, here);
        }
        if (typeof value === 'string') return replaceInText(key, value, here, spec?.type === 'JSON' || !spec);
        // The name of the input was judged above; what it holds is judged by the names in it.
        return isSecretKey(key) ? value : replaceMembers(value, here, key);
      }
    };

    /** Anything else a file can hold (settings, a step's look), by its names; `titles` says whose it is. */
    const readRest = (item: unknown, titles: readonly string[], key: string): unknown => (
      replaceMembers(item, { password: found => replace(found, `${titles.join(' / ') || workflow.name}: ${key}`), place: noteNames }, key)
    );

    const read = Object.fromEntries(Object.entries(level).map(([key, item]) => {
      if (key === 'edges' || key === 'parameters' || SCHEMA_KEYS.has(key)) return [key, item];
      if (key !== 'nodes' || !Array.isArray(item)) return [key, readRest(item, around, key)];
      return [key, item.map((node: unknown) => {
        if (!isRecord(node)) return node;
        const titles = [...around, nodeTitleOf(node as unknown as WorkflowNode, own(objectInfo, String(node.type)) ?? (node.node_info as NodeMetadata | undefined) ?? null)];
        return Object.fromEntries(Object.entries(node).map(([part, held]) => [part, SCHEMA_KEYS.has(part) ? held
          : VALUE_KEYS.has(part) && isRecord(held) ? readValues(node as Partial<WorkflowNode>, titles, held) : readRest(held, titles, part)]));
      })];
    }));
    if (Array.isArray(level.parameters)) {
      read.parameters = level.parameters.map((parameter: unknown) => {
        if (!isRecord(parameter)) return parameter;
        const name = String(parameter.name ?? '').trim();
        const holds = isSecretKey(name) || named.has(name);
        const place = `${around.join(' / ') || i18n.t('parameters.runPromptTitle')}: ${name}`;
        const here: Visitor = { password: found => replace(found, place), place: () => {} };
        return Object.fromEntries(Object.entries(parameter).map(([key, value]) => {
          if (key !== 'value' && key !== 'default') return [key, value];
          return [key, holds ? replaceWhole(value, here) : typeof value === 'string' ? replaceInText(name, value, here, parameter.type === 'JSON')
            : replaceMembers(value, here, name)];
        }));
      });
    }
    return read;
  };
  return readLevel(workflow as unknown as Values, []) as unknown as Workflow;
}

/**
 * `workflow` with *** in the place of each typed password and key, at every
 * depth of subgraphs, and the places that lost one ("HTTP Request: Password").
 * Without the catalogue (`objectInfo` empty) the names decide, so nothing that
 * stands under a secret's name gets out.
 */
export function withoutPasswords(workflow: Workflow, objectInfo: ObjectInfo): { workflow: Workflow; places: string[] } {
  const places = new Set<string>();
  const without = mapPasswords(workflow, objectInfo, (value, place) => {
    if (value !== REDACTED) places.add(place);
    return REDACTED;
  });
  return { workflow: without, places: [...places] };
}

/** The places where a password was taken out and nothing stands yet: they are asked for before a run. */
export function passwordsToEnter(workflow: Workflow, objectInfo: ObjectInfo): string[] {
  const places = new Set<string>();
  mapPasswords(workflow, objectInfo, (value, place) => {
    if (value === REDACTED || (isRecord(value) && value.value === REDACTED)) places.add(place);
    return value;
  });
  return [...places];
}
