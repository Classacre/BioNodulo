import { atom } from 'jotai';

export interface LightboxImage {
  src: string;
  alt: string;
  filename: string;
}

/** A file in the window that shows it: a report, a table, a text. */
export interface HtmlPreviewState {
  src: string;
  /** What the file is called, also once it is saved. */
  filename: string;
  /** What the window is called, where that is not the name of the file. */
  title?: string;
  /** Where the file lies on the engine's computer. */
  path?: string;
  /** The page the engine made of its start, for a file the app may not read again. */
  page?: string;
  /** A file of the workspace: a person's own, not one a run left. */
  own?: {
    /** Takes the text of a file that can be a workflow to the canvas; false when it is none. */
    onImport?: (text: string) => boolean;
    /** How the engine lets it be saved once it was edited: in its place or only as a copy. Left out where it may not be saved. */
    saving?: 'here' | 'copy';
  };
}

export const lightboxOpenAtom = atom(false);
export const lightboxImagesAtom = atom<LightboxImage[]>([]);
export const lightboxIndexAtom = atom(0);
export const htmlPreviewStateAtom = atom<HtmlPreviewState | null>(null);

export const openLightboxAtom = atom(
  null,
  (_get, set, payload: { images: LightboxImage[]; index: number }) => {
    set(lightboxImagesAtom, payload.images);
    set(lightboxIndexAtom, payload.index);
    set(lightboxOpenAtom, true);
  },
);
