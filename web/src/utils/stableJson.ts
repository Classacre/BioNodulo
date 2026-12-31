/** JSON with the fields of every object in one order, undefined ones left out. */
export function stableJson(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(item => stableJson(item)).join(',')}]`;
  if (value && typeof value === 'object') {
    const fields = value as Record<string, unknown>;
    return `{${Object.keys(fields).filter(name => fields[name] !== undefined).sort()
      .map(name => `${JSON.stringify(name)}:${stableJson(fields[name])}`).join(',')}}`;
  }
  return JSON.stringify(value) ?? 'null';
}
