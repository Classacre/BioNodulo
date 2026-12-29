// What Quick Add's search and the box that waits for it share: where the
// canvas leaves room for them, and what closes them.
import { useEffect, type RefObject } from 'react';
import type { NodeMetadata, ObjectInfo } from '../../types';
import { closeQuickAdd, type QuickAddState, type ScreenRect } from '../../features/canvasInput/quickAdd';

export const WIDTH = 360;
export const MAX_HEIGHT = 420;
export const EDGE_ROOM = 16;
// What covers the canvas inside its box: the search never opens under them.
const COVER_SELECTOR = '.react-flow__minimap, .react-flow__controls, .bottom-console';

export interface QuickAddProps {
  objectInfo: ObjectInfo;
  /** The canvas: the search stays inside it, clear of the panels docked over it. */
  hostRef: RefObject<HTMLElement | null>;
  onAdd: (meta: NodeMetadata, request: QuickAddState) => void;
}

export function canvasArea(host: HTMLElement | null): { area: ScreenRect; covers: ScreenRect[] } {
  if (!host) return { area: { left: 0, top: 0, right: window.innerWidth, bottom: window.innerHeight }, covers: [] };
  const box = host.getBoundingClientRect();
  const style = getComputedStyle(host);
  const inset = (name: string) => {
    const value = parseFloat(style.getPropertyValue(name));
    return Number.isFinite(value) && value > 0 ? value : 0;
  };
  const area = {
    left: box.left + inset('--left-panel-inset'), top: box.top,
    right: box.right - inset('--right-panel-inset'), bottom: box.bottom,
  };
  const covers = [...document.querySelectorAll<HTMLElement>(COVER_SELECTOR)]
    .filter(element => host.contains(element) || element.classList.contains('bottom-console'))
    .map(element => element.getBoundingClientRect())
    .filter(rect => rect.width > 0 && rect.height > 0)
    .map(rect => ({ left: rect.left, top: rect.top, right: rect.right, bottom: rect.bottom }));
  return { area, covers };
}

/** Closes the search when a press lands or focus goes elsewhere; returns the blur handler. */
export function useQuickAddLeft(popoverRef: RefObject<HTMLElement | null>): () => void {
  // A press anywhere else closes it; so does focus leaving it while the
  // window keeps focus (Tab past the last control).
  useEffect(() => {
    const onPointerDown = (event: PointerEvent) => {
      if (!(event.target instanceof Node) || !popoverRef.current?.contains(event.target)) closeQuickAdd();
    };
    window.addEventListener('pointerdown', onPointerDown, true);
    return () => window.removeEventListener('pointerdown', onPointerDown, true);
  }, [popoverRef]);
  return () => {
    requestAnimationFrame(() => {
      const popover = popoverRef.current;
      if (popover && document.hasFocus() && !popover.contains(document.activeElement)) closeQuickAdd();
    });
  };
}
