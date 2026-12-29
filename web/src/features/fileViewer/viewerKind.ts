/** How the viewer shows a file, by its name. A file it has no form for is text. */
export type ViewerKind = 'table' | 'json' | 'jsonLines' | 'markdown' | 'text';

const KINDS = new Map<string, ViewerKind>(Object.entries({
  csv: 'table', tsv: 'table', tab: 'table', vcf: 'table', gff: 'table', gff3: 'table', gtf: 'table', bed: 'table',
  json: 'json', geojson: 'json', ipynb: 'json', jsonl: 'jsonLines', ndjson: 'jsonLines',
  md: 'markdown', markdown: 'markdown',
}));

export const extensionOf = (name: string): string => /\.([^.\\/]+)$/.exec(name)?.[1].toLowerCase() ?? '';

export function viewerKind(name: string): ViewerKind {
  return KINDS.get(extensionOf(name)) ?? 'text';
}
