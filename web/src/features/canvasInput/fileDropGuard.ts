// A file from the desktop never takes the editor's place. The browser opens a
// file nothing on the page takes, in this tab or in another one, so every such
// drag is answered here: over the canvas it is accepted (fileDrop.ts, loaded
// when the first file comes over the window), anywhere else it is refused.
// Listens on the window, after every handler of the page: a surface that takes
// files itself (the DOI upload) has said so by then.
import { notifyCodeLoadFailure } from '../../utils/codeLoadNotice';

const DRAGS = ['dragstart', 'dragend', 'dragenter', 'dragover', 'drop'] as const;

/** Starts watching the window's drags; returns what stops it. */
export function guardFileDrops(): () => void {
  let startedHere = false;
  const onDrag = (event: DragEvent) => {
    const { dataTransfer, target, type } = event;
    if (type === 'dragstart' || type === 'dragend') {
      startedHere = type === 'dragstart';
      return;
    }
    if (event.defaultPrevented || !dataTransfer?.types.includes('Files')) return;
    // A picture dragged inside the page carries a file too, and always an
    // address. Both are asked for: no dragend comes from a picture that was
    // removed meanwhile, and a file from the desktop must still be taken then.
    if (startedHere && dataTransfer.types.includes('text/uri-list')) return;
    // The target can be a text node.
    const at = target instanceof Element ? target : (target as Node | null)?.parentElement;
    // A file field takes the file itself.
    if (at?.closest('input[type=file]')) return;
    event.preventDefault();
    const canvas = at?.closest<HTMLElement>('.main-canvas') ?? null;
    dataTransfer.dropEffect = canvas ? 'copy' : 'none';
    // Read now: the list is empty once the event is over.
    const files = type === 'drop' ? [...dataTransfer.files] : null;
    // While the file is only moved, a failed load is not worth a message for every event.
    import('./fileDrop').then(unit => unit.onFileDrag(canvas, files), error => { if (files) notifyCodeLoadFailure(error); });
  };
  for (const type of DRAGS) addEventListener(type, onDrag);
  return () => { for (const type of DRAGS) removeEventListener(type, onDrag); };
}
