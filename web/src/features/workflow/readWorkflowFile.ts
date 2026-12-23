// Reading a file a person hands the editor, chosen in the Import dialog or
// dropped on the canvas: which format it is, and the workflow in it. Both ways
// in use these checks, so what one opens the other opens too.
import type { Workflow } from '../../types';
import { extractWorkflowFromPng } from '../../utils/pngMetadata';

export type ImportFormat = 'json' | 'snakemake' | 'nextflow' | 'cwl' | 'galaxy';

/** What the Import dialog opens with when a file was dropped for it. */
export interface ImportDraft {
  format: ImportFormat;
  source: string;
}

const FORMAT_OF_EXTENSION = new Map<string | undefined, ImportFormat>([
  ['json', 'json'], ['smk', 'snakemake'], ['nf', 'nextflow'], ['cwl', 'cwl'], ['ga', 'galaxy'],
]);

/** The format a file of this name holds, or null when it is no workflow file. */
export function importFormatOf(name: string): ImportFormat | null {
  const lower = name.toLowerCase();
  // Snakemake's own default name has no extension.
  if (lower === 'snakefile') return 'snakemake';
  // The bundle the CWL export saves is JSON around CWL files.
  if (lower.endsWith('.cwl-bundle.json')) return 'cwl';
  return FORMAT_OF_EXTENSION.get(lower.split('.').pop()) ?? null;
}

export function isPngFile(file: Pick<File, 'name' | 'type'>): boolean {
  return file.type === 'image/png' || file.name.toLowerCase().endsWith('.png');
}

/** `value` when it is a BioNodulo workflow: nodes with an id of their own and a type, and links between them. */
export function asWorkflow(value: unknown): Workflow | null {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return null;
  const candidate = value as Record<string, unknown>;
  if (!Array.isArray(candidate.nodes) || !Array.isArray(candidate.edges)) return null;
  if (!candidate.nodes.every(node => node && typeof node === 'object'
    && typeof node.id === 'string' && typeof node.type === 'string')) return null;
  const ids = new Set(candidate.nodes.map(node => node.id as string));
  if (ids.size !== candidate.nodes.length) return null;
  if (!candidate.edges.every(edge => {
    if (!edge || typeof edge !== 'object') return false;
    const from = edge.from;
    const to = edge.to;
    return from && typeof from === 'object' && typeof from.node === 'string'
      && to && typeof to === 'object' && typeof to.node === 'string'
      && ids.has(from.node) && ids.has(to.node);
  })) return null;
  return candidate as unknown as Workflow;
}

/** The workflow a PNG carries, or null. Rejects when the file cannot be read. */
export async function workflowInPng(file: File): Promise<Workflow | null> {
  return asWorkflow(extractWorkflowFromPng(new Uint8Array(await file.arrayBuffer())));
}

/**
 * The file as text. Rejects when it cannot be read. A FileReader and not
 * file.text(), which takes every file for UTF-8: this one follows a byte order
 * mark, so JSON saved as UTF-16 is read too.
 */
export function readText(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result as string);
    reader.onerror = () => reject(reader.error);
    reader.readAsText(file);
  });
}
