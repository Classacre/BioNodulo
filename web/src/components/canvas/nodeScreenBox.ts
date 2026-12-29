// Where a node is on the screen, for a popover beside it (its log, its comments).
import { useLayoutEffect, useState } from 'react';
import { useStore } from '@xyflow/react';
import type { PopoverAnchor } from './popoverPlacement';

function sameBox(a: PopoverAnchor | undefined, b: PopoverAnchor): boolean {
  return a !== undefined && a.left === b.left && a.top === b.top && a.right === b.right && a.bottom === b.bottom;
}

function boxOf(rect: DOMRect): PopoverAnchor {
  return { left: rect.left, top: rect.top, right: rect.right, bottom: rect.bottom };
}

/**
 * The canvas minus the side panels docked over it, so the popover is not
 * hidden under the runs drawer or the library.
 */
function freeCanvasArea(canvas: HTMLElement): PopoverAnchor {
  const host = canvas.closest<HTMLElement>('.workflow-canvas-host');
  if (!host) return { left: 0, top: 0, right: window.innerWidth, bottom: window.innerHeight };
  const style = getComputedStyle(host);
  const inset = (name: string) => {
    const value = parseFloat(style.getPropertyValue(name));
    return Number.isFinite(value) && value > 0 ? value : 0;
  };
  const box = boxOf(host.getBoundingClientRect());
  return { ...box, left: box.left + inset('--left-panel-inset'), right: box.right - inset('--right-panel-inset') };
}

/** Where a node is on the screen and the part of the canvas a popover beside it may use. */
export interface NodeScreenBox {
  anchor: PopoverAnchor;
  area: PopoverAnchor;
}

/**
 * The box of node `nodeId` on the screen, for a popover beside it. It comes
 * from React Flow's store, not from the page: on a large level React Flow
 * unmounts the nodes that leave the view, and a popover stays open beside its
 * node while that node is merely off screen. It follows the view as it pans or
 * zooms and the node as it moves or changes size (a result block appearing
 * under a finished node); `onGone` is called when the node is no longer on
 * this canvas. Absolute positions, so a node inside a frame is found too.
 */
export function useNodeScreenBox(nodeId: string, onGone: () => void): NodeScreenBox | null {
  const transform = useStore(state => state.transform);
  const canvas = useStore(state => state.domNode);
  const position = useStore(state => state.nodeLookup.get(nodeId)?.internals.positionAbsolute);
  // A string, so the selector result only changes when the size does.
  const size = useStore(state => {
    const measured = state.nodeLookup.get(nodeId)?.measured;
    return measured ? `${measured.width ?? 0}x${measured.height ?? 0}` : '';
  });
  const [box, setBox] = useState<NodeScreenBox | null>(null);
  useLayoutEffect(() => {
    if (!position) {
      onGone();
      return;
    }
    if (!canvas) return;
    const [x, y, zoom] = transform;
    const [width, height] = size.split('x').map(Number);
    const origin = canvas.getBoundingClientRect();
    const left = origin.left + x + position.x * zoom;
    const top = origin.top + y + position.y * zoom;
    const anchor = { left, top, right: left + (width || 0) * zoom, bottom: top + (height || 0) * zoom };
    const area = freeCanvasArea(canvas);
    setBox(previous => (sameBox(previous?.anchor, anchor) && sameBox(previous?.area, area) ? previous : { anchor, area }));
  }, [nodeId, onGone, canvas, transform, position, size]);
  return box;
}
