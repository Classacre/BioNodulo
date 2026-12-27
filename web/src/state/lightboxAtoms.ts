import { atom } from 'jotai';

export interface LightboxImage {
  src: string;
  alt: string;
  filename: string;
}

/** A file of a run in the window that shows it: a report, a table, a text. */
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
