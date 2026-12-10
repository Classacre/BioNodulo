// Tells the overlay rule (features/layout/canvasOverlays.ts) what the person
// works on: where the selected nodes and the node being edited are drawn, the
// field being typed in, and whether the canvas has just changed under the
// minimap. Asked again when the selection or the keyboard moves, when the view
// comes to rest and when the canvas changes size or a panel lies over it.
import { useCallback, useEffect, useRef, type RefObject } from 'react';
import { useOnViewportChange } from '@xyflow/react';
import { getDefaultStore } from 'jotai';
import {
  canvasOverlaysAtom, islandYields, minimapPlace, type MinimapPlace,
} from '../../../features/layout/canvasOverlays';
import { shellLayoutAtom } from '../../../features/layout/shellLayout';
import type { Box } from '../../../utils/cameraPolicy';
import { measureCanvasCover } from '../../../utils/canvasFreeArea';
import { editedField } from './useCanvasResize';

interface OverlaysInput {
  hostRef: RefObject<HTMLDivElement | null>;
  /** The selected nodes and frames. */
  selectedIds: readonly string[];
}

export function useCanvasOverlays({ hostRef, selectedIds }: OverlaysInput): void {
  const selectedRef = useRef(selectedIds); selectedRef.current = selectedIds;
  // The canvas changed under the minimap (a panel, the console): until the
  // person moves the view, the minimap keeps off every node.
  const avoidNodes = useRef(false);
  // The minimap's size as last drawn.
  const minimapSize = useRef<{ width: number; height: number } | null>(null);
  const frame = useRef(0);

  const evaluate = useCallback(() => {
    const host = hostRef.current;
    const canvas = host?.getBoundingClientRect();
    if (!host || !canvas || !canvas.width || !canvas.height) return;
    const toCanvas = (rect: DOMRect): Box => ({ x: rect.left - canvas.left, y: rect.top - canvas.top, width: rect.width, height: rect.height });
    const drawn = Array.from(host.querySelectorAll<HTMLElement>('.react-flow__node'))
      .filter(element => !element.classList.contains('react-flow__node-group'));
    const field = editedField(host);
    const edited = field?.closest<HTMLElement>('.react-flow__node')?.dataset.id;
    const focusIds = new Set(edited ? [...selectedRef.current, edited] : selectedRef.current);
    const focus = drawn.filter(element => focusIds.has(element.dataset.id ?? '')).map(element => toCanvas(element.getBoundingClientRect()));

    const minimap = host.querySelector<HTMLElement>('.react-flow__minimap');
    const shown = minimap?.getBoundingClientRect();
    if (shown && shown.width > 0 && shown.height > 0) minimapSize.current = { width: shown.width, height: shown.height };
    let place: MinimapPlace = 'bottom';
    if (minimap && minimapSize.current) {
      place = minimapPlace({
        width: canvas.width,
        height: canvas.height,
        insetRight: measureCanvasCover(host).edges.right,
        size: minimapSize.current,
        focus,
        nodes: avoidNodes.current ? drawn.map(element => toCanvas(element.getBoundingClientRect())) : null,
      });
    }

    const island = document.querySelector('.island')?.getBoundingClientRect();
    const yields = islandYields(field ? toCanvas(field.getBoundingClientRect()) : null, island && island.width > 0 ? toCanvas(island) : null);

    const store = getDefaultStore();
    const now = store.get(canvasOverlaysAtom);
    if (now.minimap !== place || now.islandYields !== yields) store.set(canvasOverlaysAtom, { minimap: place, islandYields: yields });
  }, [hostRef]);

  // After the frame that draws the change: the nodes and the panels are where they will be.
  const schedule = useCallback(() => {
    if (frame.current) cancelAnimationFrame(frame.current);
    frame.current = requestAnimationFrame(() => {
      frame.current = 0;
      evaluate();
    });
  }, [evaluate]);

  const selectionKey = selectedIds.join('\n');
  useEffect(() => { schedule(); }, [selectionKey, schedule]);
  useOnViewportChange({ onEnd: schedule });

  useEffect(() => {
    const host = hostRef.current;
    if (!host) return;
    const store = getDefaultStore();
    const canvasChanged = () => {
      avoidNodes.current = true;
      // A frame later than the view kept for the change (useCanvasResize).
      requestAnimationFrame(schedule);
    };
    let last = { width: host.clientWidth, height: host.clientHeight };
    const observer = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(() => {
      const next = { width: host.clientWidth, height: host.clientHeight };
      if (next.width === last.width && next.height === last.height) return;
      last = next;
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
      if (event.type === 'wheel' || (event.target instanceof Element && event.target.closest('.react-flow__pane'))) avoidNodes.current = false;
    };
    host.addEventListener('pointerdown', onPress, true);
    host.addEventListener('wheel', onPress, { capture: true, passive: true });
    host.addEventListener('focusin', schedule);
    host.addEventListener('focusout', schedule);
    return () => {
      observer?.disconnect();
      stopLayout();
      host.removeEventListener('pointerdown', onPress, true);
      host.removeEventListener('wheel', onPress, true);
      host.removeEventListener('focusin', schedule);
      host.removeEventListener('focusout', schedule);
      if (frame.current) cancelAnimationFrame(frame.current);
      store.set(canvasOverlaysAtom, { minimap: 'bottom', islandYields: false });
    };
  }, [hostRef, schedule]);
}
