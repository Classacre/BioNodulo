// Tells the overlay rule (features/layout/canvasOverlayRule.ts) what the
// canvas holds: where the nodes, the selected nodes and the node being edited
// are drawn, the field being typed in, and whether the canvas has just changed
// under the minimap. Asked again when the selection or the keyboard moves,
// when the view comes to rest, when the canvas changes size or a panel lies
// over it, and when a node comes, goes, moves or changes size while the view
// stands still; never while a pointer is down. Loaded once the canvas is on screen (see useCanvasOverlays).
import { getDefaultStore } from 'jotai';
import { canvasOverlaysAtom } from '../../../features/layout/canvasOverlays';
import {
  FRAME_HEADER, islandPlace, islandYields, minimapBox, minimapPlace, type MinimapPlace,
} from '../../../features/layout/canvasOverlayRule';
import { shellLayoutAtom } from '../../../features/layout/shellLayout';
import type { Box } from '../../../utils/cameraPolicy';
import { freeArea, measureCanvasCover, overlaps } from '../../../utils/canvasFreeArea';
import { editedField } from '../editedField';

/** A press on these is not a press on the empty pane, though React Flow's pane holds them all. */
const ON_CONTENT = '.react-flow__node, .react-flow__edge, .react-flow__nodesselection, .react-flow__handle, .react-flow__edgeupdater';
/** The room the status pill keeps from the zoom buttons and the minimap's corner. */
const BAND_GAP = 8;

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
  // A pointer is down in the canvas: nothing moves during a gesture.
  let pressed = false;
  // The view's transform when the person pressed the empty pane, to tell a pan from a click.
  let pressedOnPane: string | null = null;
  const viewportTransform = () => host.querySelector<HTMLElement>('.react-flow__viewport')?.style.transform ?? '';
  // The view's transform when the rule was last asked.
  let viewAtEvaluate = '';

  // After the frame that draws the change: the nodes and the panels are where they will be.
  const schedule = () => {
    if (frame) cancelAnimationFrame(frame);
    frame = requestAnimationFrame(() => {
      frame = 0;
      evaluate();
    });
  };

  // Nodes that come, go, move (React Flow moves a node by its style) or grow,
  // while the view stands still. A wheel zoom or a trackpad pan sets no
  // pointer down, yet on a large canvas React Flow mounts and unmounts the
  // nodes it culls on every frame of it: then the rule waits for the view to
  // come to rest (useCanvasOverlays asks again then), and nothing hops during
  // the gesture.
  const nodesChanged = () => { if (viewportTransform() === viewAtEvaluate) schedule(); };
  const nodeMoves = new MutationObserver(nodesChanged);
  const nodeSizes = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(nodesChanged);
  const watchNode = (node: Element) => {
    nodeMoves.observe(node, { attributes: true, attributeFilter: ['style'] });
    nodeSizes?.observe(node);
  };
  const nodeSet = new MutationObserver(records => {
    for (const record of records) {
      record.addedNodes.forEach(node => { if (node instanceof Element && node.classList.contains('react-flow__node')) watchNode(node); });
      record.removedNodes.forEach(node => { if (node instanceof Element) nodeSizes?.unobserve(node); });
    }
    nodesChanged();
  });
  let layer: Element | null = null;
  const watchLayer = () => {
    if (layer?.isConnected) return;
    layer = host.querySelector('.react-flow__nodes');
    if (!layer) return;
    nodeSet.observe(layer, { childList: true });
    layer.querySelectorAll('.react-flow__node').forEach(watchNode);
  };

  const evaluate = () => {
    if (pressed) return;
    viewAtEvaluate = viewportTransform();
    watchLayer();
    const canvas = host.getBoundingClientRect();
    if (!canvas.width || !canvas.height) return;
    const toCanvas = (rect: DOMRect): Box => ({ x: rect.left - canvas.left, y: rect.top - canvas.top, width: rect.width, height: rect.height });
    const drawn = Array.from(host.querySelectorAll<HTMLElement>('.react-flow__node'))
      .filter(element => !element.classList.contains('react-flow__node-group'));
    const field = editedField(host);
    const edited = field?.closest<HTMLElement>('.react-flow__node')?.dataset.id;
    const focusIds = new Set(edited ? [...selected(), edited] : selected());
    const focus = drawn.filter(element => focusIds.has(element.dataset.id ?? '')).map(element => toCanvas(element.getBoundingClientRect()));
    // A frame counts by its header, where its title is pressed and dragged.
    const nodes = [
      ...drawn.map(element => toCanvas(element.getBoundingClientRect())),
      ...Array.from(host.querySelectorAll('.react-flow__node-group'), element => ({ ...toCanvas(element.getBoundingClientRect()), height: FRAME_HEADER })),
    ];
    const now = store.get(canvasOverlaysAtom);
    const cover = measureCanvasCover(host);

    const minimap = host.querySelector<HTMLElement>('.react-flow__minimap');
    const shown = minimap?.getBoundingClientRect();
    const minimapDrawn = Boolean(shown && shown.width > 0 && shown.height > 0);
    if (shown && minimapDrawn) minimapSize = { width: shown.width, height: shown.height };
    let place: MinimapPlace = 'bottom';
    if (minimap && minimapSize) {
      place = minimapPlace({
        width: canvas.width,
        height: canvas.height,
        insetRight: cover.edges.right,
        size: minimapSize,
        focus,
        nodes,
        keepOffNodes: avoidNodes,
        current: now.minimap,
      });
    }

    const islandElement = document.querySelector<HTMLElement>('.island');
    const island = islandElement?.getBoundingClientRect();
    const resting = Boolean(islandElement?.classList.contains('island-min'));
    // Only the resting pill is shifted (styles/ux/shell.css); without the shift it is where a message opens.
    const drawnShift = resting && islandElement ? parseFloat(getComputedStyle(islandElement).getPropertyValue('--island-shift')) || 0 : 0;
    const islandBox = island && island.width > 0 ? toCanvas(island) : null;
    const unshifted = islandBox ? { ...islandBox, x: islandBox.x - drawnShift } : null;
    const fieldBox = field ? toCanvas(field.getBoundingClientRect()) : null;
    const yields = islandYields(fieldBox, unshifted) || Boolean(fieldBox && islandBox && overlaps(fieldBox, islandBox));

    let islandShift = now.islandShift;
    if (resting && unshifted && !yields) {
      // Between the zoom buttons and the minimap's bottom corner, where a folded or raised minimap comes back to.
      const left = Math.max(cover.edges.left, ...freeArea(cover).obstacles
        .filter(obstacle => obstacle.x + obstacle.width / 2 < canvas.width / 2)
        .map(obstacle => obstacle.x + obstacle.width));
      const right = minimapDrawn && minimapSize
        ? minimapBox({ width: canvas.width, height: canvas.height, insetRight: cover.edges.right, size: minimapSize }, 'bottom').x
        : canvas.width - cover.edges.right;
      islandShift = islandPlace({
        pill: unshifted,
        shift: now.islandShift,
        band: { left: left + BAND_GAP, right: right - BAND_GAP },
        nodes,
        focus,
      });
    }

    if (now.minimap !== place || now.islandYields !== yields || now.islandShift !== islandShift) {
      store.set(canvasOverlaysAtom, { minimap: place, islandYields: yields, islandShift });
    }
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
  // Only the person's pan or zoom puts nodes under the minimap: a wheel, or a
  // press on the empty pane that moved the view by the time it was let go (a
  // pan with the middle or right button). A press on a node, a link or the
  // selection, and a click or a selection box that leaves the view where it
  // was, are not.
  const onPress = (event: PointerEvent) => {
    pressed = true;
    const target = event.target instanceof Element ? event.target : null;
    pressedOnPane = target?.closest('.react-flow__pane') && !target.closest(ON_CONTENT) ? viewportTransform() : null;
  };
  const onRelease = () => {
    if (!pressed) return;
    pressed = false;
    if (pressedOnPane !== null && viewportTransform() !== pressedOnPane) avoidNodes = false;
    pressedOnPane = null;
    schedule();
  };
  const onWheel = () => { avoidNodes = false; };
  host.addEventListener('pointerdown', onPress, true);
  // On the window, so that a handler that stops the release cannot hide it.
  window.addEventListener('pointerup', onRelease, true);
  window.addEventListener('pointercancel', onRelease, true);
  window.addEventListener('blur', onRelease);
  host.addEventListener('wheel', onWheel, { capture: true, passive: true });
  host.addEventListener('focusin', schedule);
  host.addEventListener('focusout', schedule);
  watchLayer();
  schedule();

  return {
    schedule,
    stop: () => {
      observer?.disconnect();
      nodeSet.disconnect();
      nodeMoves.disconnect();
      nodeSizes?.disconnect();
      stopLayout();
      host.removeEventListener('pointerdown', onPress, true);
      window.removeEventListener('pointerup', onRelease, true);
      window.removeEventListener('pointercancel', onRelease, true);
      window.removeEventListener('blur', onRelease);
      host.removeEventListener('wheel', onWheel, true);
      host.removeEventListener('focusin', schedule);
      host.removeEventListener('focusout', schedule);
      if (frame) cancelAnimationFrame(frame);
      store.set(canvasOverlaysAtom, { minimap: 'bottom', islandYields: false, islandShift: 0 });
    },
  };
}
