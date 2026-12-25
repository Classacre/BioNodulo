import type { NodeMetadata } from './types';

export function valuesFromUnknownRecord<T>(value: unknown): T[] {
  if (Array.isArray(value)) return value as T[];
  if (value && typeof value === 'object') return Object.values(value as Record<string, T>);
  return [];
}

/**
 * The values a new node starts with: the declared defaults, and for a required
 * input without one an empty text, the first choice or "no". A required number
 * without a default stays unset: any number stored for it would be a value
 * nobody chose, and nothing would say that the field still has to be filled in.
 */
export function defaultsFor(meta: NodeMetadata): Record<string, unknown> {
  const defs: Record<string, unknown> = {};
  const inputs = meta.input_types;
  for (const section of ['required', 'optional'] as const) {
    if (!inputs?.[section]) continue;
    for (const [key, spec] of Object.entries(inputs[section])) {
      if (spec.default !== undefined) defs[key] = spec.default;
      else if (section === 'optional' || spec.type === 'INT' || spec.type === 'FLOAT') continue;
      else if (spec.type === 'BOOLEAN') defs[key] = false;
      else if (spec.options) defs[key] = spec.options[0];
      else defs[key] = '';
    }
  }
  return defs;
}

export function saveToFile(content: string, filename: string, mime = 'application/octet-stream') {
  const blob = new Blob([content], { type: mime });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}
