// Which text files can be edited here: the list of the engine
// (bionodulo/core/editable_files.py), which refuses any other.
import { extensionOf } from '../fileViewer/viewerKind';

export const EDITABLE_ENDINGS: ReadonlySet<string> = new Set([
  'csv', 'tsv', 'tab', 'txt', 'md', 'markdown', 'json', 'jsonl', 'ndjson', 'geojson', 'yaml', 'yml',
  'bed', 'gff', 'gff3', 'gtf', 'vcf', 'fa', 'fasta', 'fna', 'faa', 'log', 'r', 'py',
]);
export const MAX_EDITED_BYTES = 5 * 1024 * 1024;

export const isEditable = (name: string): boolean => EDITABLE_ENDINGS.has(extensionOf(name));

/** What a copy is called: genes.csv becomes genes-edited.csv. Where the name is taken, the engine puts a number behind it. */
export function copyName(name: string): string {
  const ending = extensionOf(name);
  const stem = ending ? name.slice(0, -ending.length - 1) : name;
  return /-edited(-\d+)?$/.test(stem) ? name : `${stem}-edited${name.slice(stem.length)}`;
}
