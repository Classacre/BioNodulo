// An input step reads what its file field holds as a file or as an address, by
// itself (source "auto"). It can also be told to take everything for an address
// ("url") or for an NCBI accession ("ncbi"): older templates and the workflows
// made from them did that, also in steps that have no Source field to change it
// back (tests/templates/test_stored_source.py). A file put into such a step
// could never be read, so the edit that puts it in sets the source to "auto",
// which reads an address in the same way.
import type { NodeMetadata } from '../types';
import { inputSpec } from './inputLinks';

/** By source, the texts it cannot read: they name a file. */
const OWN_FILE = new Map([
  // Anything but the addresses the engine downloads (_looks_like_url in nodes/builtin/input_family/adapter.py).
  ['url', /^(?!\s*(https?|ftp):\/\/\S)[^]*\S/i],
  // A place, or a name whose ending has a letter in it. An accession (NC_045512.2) is neither.
  ['ncbi', /[\\/]|\.\w*[a-z]\w*\s*$/i],
]);

/** The parameters of a step once the values in `given` are set, in one edit. */
export function withParams(meta: NodeMetadata | null | undefined, params: Record<string, unknown>, given: Record<string, unknown>): Record<string, unknown> {
  const next = { ...params, ...given };
  const own = OWN_FILE.get(String(next.source).trim().toLowerCase());
  if (own && !('source' in given) && (inputSpec(meta, 'source')?.options?.includes('auto') ?? true)
    && Object.keys(given).some(key => inputSpec(meta, key)?.brings_in && [given[key]].flat().some(text => text && own.test(text as string)))) next.source = 'auto';
  return next;
}
