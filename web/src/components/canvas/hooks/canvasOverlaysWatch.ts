// Tells the overlay rule (features/layout/canvasOverlays.ts) what the person
// works on: where the selected nodes and the node being edited are drawn, the
// field being typed in, and whether the canvas has just changed under the
// minimap. Asked again when the selection or the keyboard moves, when the view
// comes to rest and when the canvas changes size or a panel lies over it.
// Loaded once the canvas is on screen (see useCanvasOverlays).
import { getDefaultStore } from 'jotai';
import {
  canvasOverlaysAtom, islandYields, minimapPlace, type MinimapPlace,
} from '../../../features/layout/canvasOverlays';
import { shellLayoutAtom } from '../../../features/layout/shellLayout';
import type { Box } from '../../../utils/cameraPolicy';
import { measureCanvasCover } from '../../../utils/canvasFreeArea';
import { editedField } from '../editedField';

/** How much of a frame's top is its header, where its title is pressed and dragged. */
const FRAME_HEADER = 40;

export interface OverlaysWatch {
  /** Asks the rule again, after the frame that draws what changed. */
  schedule: () => void;
  stop: () => void;
}

/** Starts telling the rule about the canvas `host`; `selected` gives the selected nodes and frames. */
export function watchCanvasOverlays(host: HTMLElement, selected: () => readonly string[]): OverlaysWatch {
  const store = getDefaultStore();
  // The canvas changed under the minimap (a panel, the console): until the
  // person moves the view, the minimap keeps off every node.
  let avoidNodes = false;
  // The minimap's size as last drawn.
  let minimapSize: { width: number; height: number } | null = null;
  let frame = 0;

  const evaluate = () => {
    const canvas = host.getBoundingClientRect();
    if (!canvas.width || !canvas.height) return;
    const toCanvas = (rect: DOMRect): Box => ({ x: rect.left - canvas.left, y: rect.top - canvas.top, width: rect.width, height: rect.height });
    const drawn = Array.from(host.querySelectorAll<HTMLElement>('.react-flow__node'))
      .filter(element => !element.classList.contains('react-flow__node-group'));
    const field = editedField(host);
    const edited = field?.closest<HTMLElement>('.react-flow__node')?.dataset.id;
    const focusIds = new Set(edited ? [...selected(), edited] : selected());
    const focus = drawn.filter(element => focusIds.has(element.dataset.id ?? '')).map(element => toCanvas(element.getBoundingClientRect()));

    const minimap = host.querySelector<HTMLElement>('.react-flow__minimap');
    const shown = minimap?.getBoundingClientRect();
    if (shown && shown.width > 0 && shown.height > 0) minimapSize = { width: shown.width, height: shown.height };
    let place: MinimapPlace = 'bottom';
    if (minimap && minimapSize) {
      place = minimapPlace({
        width: canvas.width,
        height: canvas.height,
        insetRight: measureCanvasCover(host).edges.right,
        size: minimapSize,
        focus,
        // A frame counts by its header, where its title is pressed and dragged.
        nodes: [
          ...drawn.map(element => toCanvas(element.getBoundingClientRect())),
          ...Array.from(host.querySelectorAll('.react-flow__node-group'), element => ({ ...toCanvas(element.getBoundingClientRect()), height: FRAME_HEADER })),
        ],
        keepOffNodes: avoidNodes,
      });
    }

    const island = document.querySelector('.island')?.getBoundingClientRect();
    const yields = islandYields(field ? toCanvas(field.getBoundingClientRect()) : null, island && island.width > 0 ? toCanvas(island) : null);

    const now = store.get(canvasOverlaysAtom);
    if (now.minimap !== place || now.islandYields !== yields) store.set(canvasOverlaysAtom, { minimap: place, islandYields: yields });
  };

  // After the frame that draws the change: the nodes and the panels are where they will be.
  const schedule = () => {
    if (frame) cancelAnimationFrame(frame);
    frame = requestAnimationFrame(() => {
      frame = 0;
      evaluate();
    });
  };
  const canvasChanged = () => {
    avoidNodes = true;
    // A frame later than the view kept for the change (useCanvasResize).
    requestAnimationFrame(schedule);
  };

  let size = { width: host.clientWidth, height: host.clientHeight };
  const observer = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(() => {
    const next = { width: host.clientWidth, height: host.clientHeight };
    if (next.width === size.width && next.height === size.height) return;
    size = next;
    canvasChanged();
  });
  observer?.observe(host);
  // A panel lying over the canvas changes what covers it, not its size.
  let insets = store.get(shellLayoutAtom).insets;
  const stopLayout = store.sub(shellLayoutAtom, () => {
    const next = store.get(shellLayoutAtom).insets;
    if (next.left === insets.left && next.right === insets.right) return;
    insets = next;
    canvasChanged();
  });
  // The person takes the view in hand: what they move under the minimap stays there.
  const onPress = (event: Event) => {
    if (event.type === 'wheel' || (event.target instanceof Element && event.target.closest('.react-flow__pane'))) avoidNodes = false;
  };
  host.addEventListener('pointerdown', onPress, true);
  host.addEventListener('wheel', onPress, { capture: true, passive: true });
  host.addEventListener('focusin', schedule);
  host.addEventListener('focusout', schedule);
  schedule();

  return {
    schedule,
    stop: () => {
      observer?.disconnect();
      stopLayout();
      host.removeEventListener('pointerdown', onPress, true);
      host.removeEventListener('wheel', onPress, true);
      host.removeEventListener('focusin', schedule);
      host.removeEventListener('focusout', schedule);
      if (frame) cancelAnimationFrame(frame);
      store.set(canvasOverlaysAtom, { minimap: 'bottom', islandYields: false });
    },
  };
}
