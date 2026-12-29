import { atom } from 'jotai';
import type { CloudFile } from '@bionodulo/contract';
import type { CloudPreviewOutput } from '../utils/cloudPreview';

/** What the preview window shows: a result of a cloud run, or a file from the list of the team's cloud files. `scope` is whose it is. */
export type CloudPreviewSelection = { scope: string } & (
  | { runId: string; output: CloudPreviewOutput; file?: undefined }
  | { file: CloudFile }
);
export const cloudPreviewSelectionAtom = atom<CloudPreviewSelection | null>(null);
export const cloudNodeOutputsAtom = atom<Record<string, { runId: string; outputs: CloudPreviewOutput[] }>>({});
