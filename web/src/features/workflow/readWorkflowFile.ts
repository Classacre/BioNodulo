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

/**
 * `value` when it is a BioNodulo workflow: nodes with an id of their own and a
 * type, and a list of links. The links themselves are read on opening, which
 * leaves out what it cannot use and says so (withReadableLinks). The workflow
 * beside an exported pipeline also says how its steps run there (`portable`,
 * bionodulo/converter/run_step.py): of no use here, and wrong after an edit.
 */
export function asWorkflow(value: unknown): Workflow | null {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return null;
  const candidate = value as Record<string, unknown>;
  if (!Array.isArray(candidate.nodes) || !Array.isArray(candidate.edges)) return null;
  if (!candidate.nodes.every(node => node && typeof node === 'object'
    && typeof node.id === 'string' && typeof node.type === 'string')) return null;
  if (new Set(candidate.nodes.map(node => node.id as string)).size !== candidate.nodes.length) return null;
  if (!('portable' in candidate)) return candidate as unknown as Workflow;
  const { portable: _, ...workflow } = candidate;
  return workflow as unknown as Workflow;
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
