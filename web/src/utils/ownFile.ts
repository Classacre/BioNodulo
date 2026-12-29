// An input step reads what its file field holds as a file or as an address, by
// itself (source "auto"). It can also be told to take everything for an address
// ("url") or for an NCBI accession ("ncbi"): older templates and the workflows
// made from them did that, also in steps that have no Source field to change it
// back (tests/templates/test_stored_source.py). A file put into such a step
// could never be read, so the edit that puts it in sets the source to "auto",
// which reads an address in the same way.
import type { NodeMetadata } from '../types';

// The addresses the engine downloads (_looks_like_url in nodes/builtin/input_family/adapter.py).
const ADDRESS = /^\s*(https?|ftp):\/\/\S/i;
// An accession (NC_045512.2) has no folder in front and no ending with a letter in it.
const PLACE = /[\\/]|\.\w*[a-z]\w*\s*$/i;

/** The parameters of a step once the values in `given` are set, in one edit. */
export function withParams(meta: NodeMetadata | null | undefined, params: Record<string, unknown>, given: Record<string, unknown>): Record<string, unknown> {
  const next = { ...params, ...given };
  const source = 'source' in given ? '' : String(next.source).trim().toLowerCase();
  if (source !== 'url' && source !== 'ncbi') return next;
  const { required, optional } = meta?.input_types ?? {};
  const isOwn = (text: unknown) => typeof text === 'string' && Boolean(text.trim()) && (source === 'url' ? !ADDRESS.test(text) : PLACE.test(text));
  if (Object.keys(given).some(key => (required?.[key] ?? optional?.[key])?.brings_in && [given[key]].flat().some(isOwn))
    && (optional?.source?.options?.includes('auto') ?? true)) next.source = 'auto';
  return next;
}
