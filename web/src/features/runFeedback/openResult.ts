// Opens a file that a step left: a picture in the lightbox, any other in the
// window that shows files. On a step, in the inspector and in the list of runs.

import { useSetAtom } from 'jotai';
import { htmlPreviewStateAtom, openLightboxAtom } from '../../state/lightboxAtoms';
import { isHeadPage, previewKindForPath, previewUrl, type NodePreviewRef } from '../../utils/nodePreview';
import { fileName } from './runResults';

export type OpenResult = (file: NodePreviewRef, preview?: string | null, title?: string) => void;

/**
 * `preview` is what the step shows of the file, if anything. A view of its own
 * (a plot of a table) opens in its place; the engine's page of the first lines
 * stands in only where the file itself cannot be read. `title` names a page the
 * engine made after the file it was made of.
 */
export function useOpenResult(): OpenResult {
  const openLightbox = useSetAtom(openLightboxAtom);
  const openFile = useSetAtom(htmlPreviewStateAtom);
  return (file, preview, title) => {
    const head = preview && isHeadPage(preview) && !isHeadPage(file.path) ? preview : null;
    const path = preview && !head ? preview : file.path;
    const src = previewUrl({ ...file, path });
    const filename = fileName(path);
    if (previewKindForPath(path) === 'image') {
      // Of several pictures of the step this one, and the others beside it.
      const paths = file.pictures?.includes(path) ? file.pictures : [path];
      openLightbox({
        images: paths.map(one => ({ src: previewUrl({ ...file, path: one }), alt: fileName(one), filename: fileName(one) })),
        index: paths.indexOf(path),
      });
    }
    else openFile({ src, filename, path, ...(title && { title }), ...(head && { page: previewUrl({ ...file, path: head }) }) });
  };
}
