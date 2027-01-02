// The formats a workflow can be exported in, one entry each: its file type,
// how its content is made and how that content becomes the downloaded file.
// The export dialog shows one tab per entry; Ctrl+S in the local editor
// downloads the JSON one. No typed password or key is in any of them
// (withoutPasswords).

import { getDefaultStore } from 'jotai';
import { apiPost, ApiError } from '../../api/client';
import i18n from '../../i18n';
import { nodeCatalogAtom } from '../../state/openTab';
import type { ObjectInfo, Workflow } from '../../types';
import { saveToFile } from '../../utils';
import { embedWorkflowInPngDataUrl } from '../../utils/pngMetadata';
import { appThumbnailTheme, renderExportPicturePng } from '../../utils/workflowPicture';
import { zipArchive } from '../../utils/zipArchive';
import { withoutPasswords } from '../workflow/withoutPasswords';
import { workflowForFile } from '../workflow/workflowFile';
import '../../i18n/locales/en-surfaces/exportModal';

export type ExportFormatId = 'image' | 'json' | 'snakemake' | 'nextflow' | 'cwl' | 'galaxy' | 'references';
export type ReferenceFormat = 'ris' | 'bibtex' | 'csv';

export interface ExportOptions {
  /** Image: no background fill. */
  transparent: boolean;
  /** Image: share of the full resolution, 0.5 to 1. */
  quality: number;
  references: ReferenceFormat;
}

export const DEFAULT_EXPORT_OPTIONS: ExportOptions = Object.freeze({ transparent: false, quality: 0.92, references: 'ris' });

/** What a format can use besides the workflow and its options. */
export interface ExportContext {
  /** The node catalogue, which names and sizes the nodes in the picture and says which inputs take a password. */
  objectInfo?: ObjectInfo;
  /** Aborted when nobody waits for the content any more. */
  signal?: AbortSignal;
}

/** One file of a pipeline: its path in the download, and its text. */
export interface ExportFile {
  path: string;
  text: string;
}

/** What a format made of the workflow: an image (a PNG data URL), a text, or the files of a pipeline, the one to start first. */
export type ExportContent =
  | { kind: 'image'; dataUrl: string }
  | { kind: 'text'; text: string }
  | { kind: 'files'; files: readonly ExportFile[] };

export interface ExportSpec {
  id: ExportFormatId;
  labelKey: string;
  /** A line under the tabs that says what the file is for. */
  helpKey?: string;
  /** The file name's ending, with its dot. */
  extension(options: ExportOptions): string;
  mime(options: ExportOptions): string;
  /** The options that change what `generate` makes. */
  dependsOn: ReadonlyArray<keyof ExportOptions>;
  /** The node catalogue changes what `generate` makes. */
  usesCatalogue?: boolean;
  /** The whole workflow is in the file, so it can be opened again. */
  wholeWorkflow: boolean;
  generate(workflow: Workflow, options: ExportOptions, context?: ExportContext): Promise<ExportContent>;
}

/** The server refused the conversion for a reason it gave (a 4xx answer): an answer, not a fault. */
export function isRefusedConversion(error: unknown): boolean {
  return error instanceof ApiError && error.status >= 400 && error.status < 500;
}

/** The server's reason for a refused conversion, else the error's own message. */
export function exportErrorMessage(error: unknown): string {
  if (error instanceof ApiError && error.body && typeof error.body === 'object') {
    const detail = (error.body as { detail?: unknown }).detail;
    if (typeof detail === 'string' && detail.trim()) return detail;
  }
  return error instanceof Error ? error.message : String(error);
}

/** The text of a workflow as a JSON file: what the JSON tab shows and what Ctrl+S saves. */
export function workflowJson(workflow: Workflow, objectInfo: ObjectInfo): string {
  return JSON.stringify(workflowForFile(withoutPasswords(workflow, objectInfo).workflow), null, 2);
}

// The converters put the workflow into what they make, its parameters included.
async function converted(workflow: Workflow, format: string, objectInfo: ObjectInfo, signal?: AbortSignal): Promise<ExportContent> {
  const data = await apiPost<{ content?: string; files?: Record<string, string> }>('/workflow/export', {
    workflow: workflowForFile(withoutPasswords(workflow, objectInfo).workflow), format,
  }, { signal });
  return data.files
    ? { kind: 'files', files: Object.entries(data.files).map(([path, text]) => ({ path, text })) }
    : { kind: 'text', text: data.content ?? '' };
}

/** A pipeline of another program: a ZIP of what it starts from, its environments and a guide. */
function pipeline(id: 'snakemake' | 'nextflow' | 'cwl' | 'galaxy'): ExportSpec {
  return {
    id,
    labelKey: `exportModal.formats.${id}`,
    helpKey: `exportModal.formatHelp.${id}`,
    extension: () => '.zip',
    mime: () => 'application/zip',
    dependsOn: [],
    wholeWorkflow: false,
    generate: (workflow, _options, context) => converted(workflow, id, context?.objectInfo ?? {}, context?.signal),
  };
}

const REFERENCE_FILES: Record<ReferenceFormat, { extension: string; mime: string }> = {
  ris: { extension: '.ris', mime: 'application/x-research-info-systems' },
  bibtex: { extension: '.bib', mime: 'application/x-bibtex' },
  csv: { extension: '.csv', mime: 'text/csv' },
};

export const EXPORT_SPECS: readonly ExportSpec[] = [
  {
    id: 'image',
    labelKey: 'exportModal.formats.image',
    helpKey: 'exportModal.formatHelp.image',
    extension: () => '.png',
    mime: () => 'image/png',
    dependsOn: ['transparent', 'quality'],
    usesCatalogue: true,
    wholeWorkflow: true,
    // Drawn in the palette the editor shows, so the picture looks like the canvas.
    generate: async (workflow, options, context) => ({
      kind: 'image',
      dataUrl: await renderExportPicturePng(workflow, {
        transparent: options.transparent, quality: options.quality, objectInfo: context?.objectInfo, theme: appThumbnailTheme(),
        signal: context?.signal,
      }),
    }),
  },
  {
    id: 'json',
    labelKey: 'exportModal.formats.json',
    helpKey: 'exportModal.formatHelp.json',
    extension: () => '.json',
    mime: () => 'application/json',
    dependsOn: [],
    usesCatalogue: true,
    wholeWorkflow: true,
    generate: async (workflow, _options, context) => ({ kind: 'text', text: workflowJson(workflow, context?.objectInfo ?? {}) }),
  },
  pipeline('snakemake'),
  pipeline('nextflow'),
  pipeline('cwl'),
  pipeline('galaxy'),
  {
    id: 'references',
    labelKey: 'exportModal.formats.references',
    helpKey: 'exportModal.references.description',
    extension: options => REFERENCE_FILES[options.references].extension,
    mime: options => REFERENCE_FILES[options.references].mime,
    dependsOn: ['references'],
    wholeWorkflow: false,
    generate: (workflow, options, context) => converted(workflow, options.references, context?.objectInfo ?? {}, context?.signal),
  },
];

export function exportSpec(id: ExportFormatId): ExportSpec {
  return EXPORT_SPECS.find(spec => spec.id === id)!;
}

/** The name a download of `workflow` gets, before its ending. */
export function exportBaseName(workflow: Workflow): string {
  return workflow.name?.trim() || i18n.t('exportModal.defaultFilename');
}

function downloadBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/**
 * Downloads what a format made and returns the file's name. An image carries
 * the workflow inside it, without its passwords, so it can be imported again;
 * when the workflow cannot be put into it, this throws and nothing is downloaded.
 */
export function downloadExport(
  spec: ExportSpec, content: ExportContent, workflow: Workflow, options: ExportOptions, objectInfo: ObjectInfo,
): string {
  const name = `${exportBaseName(workflow)}${content.kind === 'files' ? `-${spec.id}` : ''}`;
  const filename = `${name}${spec.extension(options)}`;
  if (content.kind === 'files') {
    // In a folder of its own, so that unpacking it does not spread the files over another one.
    const folder = name.replace(/[\\/:*?"<>|]+/g, '-');
    const encoder = new TextEncoder();
    const files = content.files.map(file => ({ name: `${folder}/${file.path}`, data: encoder.encode(file.text) }));
    downloadBlob(new Blob([zipArchive(files)], { type: spec.mime(options) }), filename);
  } else if (content.kind === 'image') downloadBlob(embedWorkflowInPngDataUrl(content.dataUrl, withoutPasswords(workflow, objectInfo).workflow), filename);
  else saveToFile(content.text, filename, spec.mime(options));
  return filename;
}

export interface SavedCopy {
  filename: string;
  /** What the person has to know about it: a file is easily taken for a full copy. */
  note?: string;
}

const openCatalogue = (): ObjectInfo => getDefaultStore().get(nodeCatalogAtom);

/** `closing`: the tabs close behind the copy, so nothing keeps what the file leaves out. */
function savedCopy(filename: string, workflows: readonly Workflow[], closing: boolean): SavedCopy {
  const leftOut = workflows.some(workflow => withoutPasswords(workflow, openCatalogue()).places.length > 0);
  return { filename, ...(leftOut ? { note: i18n.t(closing ? 'exportModal.closedWithoutPasswords' : 'exportModal.savedWithoutPasswords') } : {}) };
}

/** Downloads the workflow as its JSON file; `closing` when its tab closes once it is saved. */
export function downloadWorkflowJson(workflow: Workflow, closing = false): SavedCopy {
  const filename = `${exportBaseName(workflow)}.json`;
  saveToFile(workflowJson(workflow, openCatalogue()), filename, 'application/json');
  return savedCopy(filename, [workflow], closing);
}

/**
 * Downloads the workflows of several tabs that are closing as one ZIP of their
 * JSON files (each named as its own download would be; a name used twice gets
 * a number).
 */
export function downloadWorkflowsArchive(workflows: readonly Workflow[]): SavedCopy {
  const encoder = new TextEncoder();
  const used = new Set<string>();
  const files = workflows.map(workflow => {
    const base = exportBaseName(workflow);
    let name = `${base}.json`;
    for (let copy = 2; used.has(name.toLowerCase()); copy += 1) name = `${base} (${copy}).json`;
    used.add(name.toLowerCase());
    return { name, data: encoder.encode(workflowJson(workflow, openCatalogue())) };
  });
  const filename = `${i18n.t('exportModal.archiveFilename')}.zip`;
  downloadBlob(new Blob([zipArchive(files)], { type: 'application/zip' }), filename);
  return savedCopy(filename, workflows, true);
}
