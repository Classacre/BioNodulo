// Which values of a step the editor hides on the screen, and a copy of a
// workflow with them hidden, for the places that show a workflow as text.
// Only the shown text is changed: what is stored and run keeps the values. What
// leaves the app loses them (features/workflow/withoutPasswords.ts). Not loaded at the start; the fields themselves read
// `password` of their input (components/canvas/ParamControl.tsx).
import type { InputSpec, NodeMetadata, ObjectInfo } from '../types';
import { holdsMembers, isSecretKey, REDACTED, redactSecrets } from './redaction';

type Fields = Record<string, unknown>;

const isFields = (value: unknown): value is Fields => typeof value === 'object' && value !== null && !Array.isArray(value);

function own<T>(record: Record<string, T> | undefined, key: unknown): T | undefined {
  return record && typeof key === 'string' && Object.prototype.hasOwnProperty.call(record, key) ? record[key] : undefined;
}

/**
 * Whether an input holds a password or a key. The catalogue marks those by the
 * declared input and by its name; an input it does not list is judged by its
 * name here.
 */
export function isSecretInput(key: string, spec: InputSpec | undefined): boolean {
  return spec ? Boolean(spec.password) : isSecretKey(key);
}

/**
 * `value` (a workflow, or an object that holds steps) with *** for each
 * password and key typed into a step, at every depth of groups. An empty value
 * and a yes or no stay: they are none. A list of headers or query parameters
 * loses only its secret members (`redactSecrets`).
 */
export function hideSecrets<T>(value: T, objectInfo: ObjectInfo = {}): T {
  const read = (item: unknown): unknown => {
    if (Array.isArray(item)) return item.map(read);
    if (!isFields(item)) return item;
    return Object.fromEntries(Object.entries(item).map(([key, entry]) => [
      key, key === 'params' && isFields(entry) ? readParams(item.type, entry) : read(entry),
    ]));
  };
  const readParams = (type: unknown, params: Fields): Fields => {
    const inputs: NodeMetadata['input_types'] = own(objectInfo, type)?.input_types;
    return Object.fromEntries(Object.entries(params).map(([key, entry]) => {
      const spec = own(inputs?.required, key) ?? own(inputs?.optional, key) ?? own(inputs?.hidden, key);
      const none = entry === '' || entry === null || entry === undefined || typeof entry === 'boolean';
      if (!none && isSecretInput(key, spec)) return [key, REDACTED];
      return [key, holdsMembers(key) ? redactSecrets(entry, key) : read(entry)];
    }));
  };
  return read(value) as T;
}
