// What a step can show of a file, by its name, and in which order. Loaded with
// the results of a run.
import { extensionOf, viewerKind } from '../fileViewer/viewerKind';
import { isHeadPage, previewKindForPath } from '../../utils/nodePreview';

/** `page`: opened by a button, never drawn on a step. `none`: nobody can show it, so a step only names it. */
export type ResultKind = 'image' | 'table' | 'text' | 'page' | 'none';
export type ShownKind = Exclude<ResultKind, 'page' | 'none'>;

/** What a step shows first when nobody chose: a picture says most, a raw text least. */
const ORDER: readonly ResultKind[] = ['image', 'table', 'text', 'page', 'none'];

/** Endings of files that hold no text. Of any other ending the first bytes decide, once somebody looks. */
const NO_TEXT = new Set((
  'bam cram bai crai csi tbi bcf gz bgz bgzf bz2 xz zst zip 7z rar tar tgz '
  + 'bw bigwig bb bigbed 2bit mmi bt2 ht2 ebwt dmnd sra sff pod5 fast5 '
  + 'h5 h5ad hdf5 loom npy npz pkl pickle parquet feather rds rda rdata db sqlite pt pth onnx '
  + 'pdf xls xlsx doc docx ppt pptx bmp tif tiff ico svgz nii dcm mgz'
).split(' '));

export function resultKind(path: string): ResultKind {
  if (previewKindForPath(path) === 'image') return 'image';
  // The engine's own pages hold the start of a table or a text.
  if (isHeadPage(path)) return /(^|[\\/])table\.html$/i.test(path) ? 'table' : 'text';
  const ending = extensionOf(path);
  if (ending === 'html' || ending === 'htm') return 'page';
  // Without an ending it can be a folder.
  if (!ending || NO_TEXT.has(ending)) return 'none';
  return viewerKind(path) === 'table' ? 'table' : 'text';
}

export const isShownKind = (kind: ResultKind): kind is ShownKind => kind !== 'page' && kind !== 'none';

/** In the order in which a step shows them; those of one kind stay as they came. */
export function inOrder<T extends { kind: ResultKind }>(results: readonly T[]): T[] {
  return ORDER.flatMap(kind => results.filter(result => result.kind === kind));
}
