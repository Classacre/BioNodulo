// The keyboard is in a field of a node only while the user is editing that
// field and can see it. A field here is a control of a node body
// (NodeWidgets); "in sight" is wholly inside the canvas, less the side panels
// lying over it, and drawn (below LOD_ZOOM the node body is hidden). Enter
// ends an edit in the field itself (paramField). This hook ends it everywhere
// else, the way a blur does, so the value is stored once, with one undo step,
// and an invalid number keeps its text and reason:
//
//  - A press anywhere outside the focused field (the canvas, another node, a
//    link, a toolbar, a panel) ends the edit before anything else sees the
//    press: in the capture phase, so a handler that stops the event or keeps
//    the focus where it is cannot leave the field focused. The press is not
//    taken: it still selects, drags or opens what it would have. A press on
//    another field of the same node in sight just moves the focus there.
//  - When the view moves (pan, wheel, zoom, Fit, Arrange, following someone,
//    a tab or a panel that changes the canvas) and the focused field is no
//    longer in sight, the edit ends. The check runs as the camera changes,
//    before the move is drawn, so a field React Flow is about to unmount
//    (large graphs draw only what is in view) is still there to be stored.
//  - A field out of sight does not take the keyboard. A press on it or on its
//    label does not focus or change it: it selects the node, as a press on
//    the node does, and moves the view to bring the whole field into sight,
//    so a second press edits it. A focus that reaches it in another way
//    leaves it again, except Tab, which moves the view the same way and
//    keeps the field. A locked view does not move, so there the press only
//    selects the node and Tab ends the edit. A field larger than the canvas
//    counts as in sight once its start is, which is as much of it as the
//    view can bring in. Tab goes on from the fields to the results below
//    them, and brings those into sight too, but they are no fields: nothing
//    is stored, so they keep the keyboard when the view moves.
import { useEffect, useRef, type RefObject } from 'react';
import { useReactFlow, useStoreApi } from '@xyflow/react';
import { LOD_ZOOM } from '../ZoomLod';

type Transform = [number, number, number];
interface Box { left: number; top: number; right: number; bottom: number }

const CONTROL = 'input, select, textarea, button';
/** Room left around a field that Tab brings into sight. */
const REVEAL_MARGIN = 12;

/** `element` when it is a control of a node body on this canvas, else null. */
function bodyControl(element: Element | null | undefined, host: HTMLElement): HTMLElement | null {
  if (!(element instanceof HTMLElement) || !element.matches(CONTROL)) return null;
  const body = element.closest('.bio-node-widgets');
  return body && host.contains(body) && body.closest('.react-flow__node') ? element : null;
}

/** The control a press on `target` goes to: the control itself, or the one its label names. */
function pressedControl(target: Element, host: HTMLElement): HTMLElement | null {
  const control = target.closest(CONTROL) ?? target.closest('label')?.control ?? null;
  return bodyControl(control, host);
}

function inset(style: CSSStyleDeclaration, name: string): number {
  const value = parseFloat(style.getPropertyValue(name));
  return Number.isFinite(value) && value > 0 ? value : 0;
}

/** What can be seen of the canvas on the screen, or null before it is laid out. */
function sightBox(host: HTMLElement): Box | null {
  const rect = host.getBoundingClientRect();
  if (!rect.width || !rect.height) return null;
  const style = getComputedStyle(host);
  return {
    left: Math.max(rect.left + inset(style, '--left-panel-inset'), 0),
    top: Math.max(rect.top, 0),
    right: Math.min(rect.right - inset(style, '--right-panel-inset'), window.innerWidth),
    bottom: Math.min(rect.bottom, window.innerHeight),
  };
}

/** The camera the canvas is drawn with now; React Flow's store can be a move ahead of the page. */
function drawnTransform(host: HTMLElement): Transform | null {
  const match = host.querySelector<HTMLElement>('.react-flow__viewport')?.style.transform
    .match(/translate\(\s*([^,\s]+)px,\s*([^)\s]+)px\)\s*scale\(\s*([^)\s]+)\)/);
  const transform = match?.slice(1, 4).map(Number);
  return transform && transform.every(Number.isFinite) && transform[2] > 0 ? transform as Transform : null;
}

/** Whether the span [from, from + size] is in sight in [min, max]: wholly, or from its start when it is larger. */
function spanInSight(from: number, size: number, min: number, max: number): boolean {
  if (size > max - min) return from >= min - 0.5 && from <= min + REVEAL_MARGIN + 0.5;
  return from >= min - 0.5 && from + size <= max + 0.5;
}

/**
 * Whether `field` is wholly in sight with the canvas drawn at `camera` (as it
 * is drawn now when omitted). A field the page has not laid out has nothing
 * to judge it by and counts as in sight.
 */
function inSight(field: HTMLElement, host: HTMLElement, camera?: Transform): boolean {
  const rect = field.getBoundingClientRect();
  const box = sightBox(host);
  if ((!rect.width && !rect.height) || !box) return true;
  let { left, top, width, height } = rect;
  const drawn = camera && drawnTransform(host);
  const origin = host.querySelector('.react-flow')?.getBoundingClientRect();
  if (camera && drawn && origin && camera.some((value, index) => value !== drawn[index])) {
    if (camera[2] < LOD_ZOOM) return false;
    const scale = camera[2] / drawn[2];
    left = origin.left + camera[0] + (left - origin.left - drawn[0]) * scale;
    top = origin.top + camera[1] + (top - origin.top - drawn[1]) * scale;
    width *= scale;
    height *= scale;
  } else if (getComputedStyle(field).visibility !== 'visible') {
    return false;
  }
  return spanInSight(left, width, box.left, box.right) && spanInSight(top, height, box.top, box.bottom);
}

/** How far to move the span [from, to] to bring it inside [min, max] with a margin; its start wins when it does not fit. */
function shiftInto(from: number, to: number, min: number, max: number): number {
  if (from < min + REVEAL_MARGIN) return min + REVEAL_MARGIN - from;
  if (to > max - REVEAL_MARGIN) return Math.max(max - REVEAL_MARGIN - to, min + REVEAL_MARGIN - from);
  return 0;
}

export function useFieldFocusGuard({ hostRef, locked }: { hostRef: RefObject<HTMLDivElement | null>; locked: boolean }): void {
  const store = useStoreApi();
  const rf = useReactFlow();
  const lockedRef = useRef(locked); lockedRef.current = locked;

  useEffect(() => {
    const host = hostRef.current;
    if (!host) return;
    const focusedField = () => bodyControl(document.activeElement, host);

    const onPointerDown = (event: PointerEvent) => {
      const field = focusedField();
      const target = event.target instanceof Element ? event.target : null;
      if (!field || !target || (field.closest('label') ?? field).contains(target)) return;
      const pressed = pressedControl(target, host);
      const sameNode = pressed?.closest('.bio-node-widgets') === field.closest('.bio-node-widgets');
      if (pressed && target.closest(CONTROL) === pressed && sameNode && inSight(pressed, host)) return;
      field.blur();
    };
    // Moves the view by the least that brings the whole of `field` into sight
    // (its start, when it is larger than the canvas); false when the view
    // cannot move (locked, or zoomed out so far that fields are hidden).
    const reveal = (field: HTMLElement): boolean => {
      const box = sightBox(host);
      const { x, y, zoom } = rf.getViewport();
      if (!box || lockedRef.current || zoom < LOD_ZOOM) return false;
      const rect = field.getBoundingClientRect();
      const dx = shiftInto(rect.left, rect.right, box.left, box.right);
      const dy = shiftInto(rect.top, rect.bottom, box.top, box.bottom);
      void rf.setViewport({ x: x + dx, y: y + dy, zoom });
      return true;
    };

    // Neither the focus (mousedown) nor a label's activation (click) reaches a
    // field out of sight; the press brings it into sight instead. The click
    // that ends that press is judged by where the field was at the press: by
    // then the view has moved and the field is in sight.
    let pressedOut: HTMLElement | null = null;
    const outOfSight = (target: EventTarget | null): HTMLElement | null => {
      const control = target instanceof Element ? pressedControl(target, host) : null;
      return control !== null && control.matches('input, select, textarea') && !inSight(control, host) ? control : null;
    };
    const onMouseDown = (event: MouseEvent) => {
      pressedOut = outOfSight(event.target);
      if (!pressedOut) return;
      event.preventDefault();
      reveal(pressedOut);
    };
    // The click still goes on to the node, which it selects. A label's click
    // is cancelled, so it does not pass to its field; so is a colour swatch's,
    // which would open its chooser. A check box is turned over by the browser
    // before a click from the pointer or the keyboard is dispatched, and React
    // commits it from the click: it is turned back here, before React looks,
    // so there is no change to commit. Cancelling the click instead would turn
    // it over once more after the dispatch in some engines (jsdom) and not in
    // others. A click event made by a script turns nothing over, so nothing is
    // turned back.
    const onClick = (event: Event) => {
      const target = event.target instanceof Element ? event.target : null;
      const pressed = target ? pressedControl(target, host) : null;
      const held = pressed !== null && pressed === pressedOut;
      pressedOut = null;
      if (!target || (!held && !outOfSight(target))) return;
      const control = target.closest(CONTROL);
      if (!control && target.closest('label')) event.preventDefault();
      else if (control instanceof HTMLInputElement && control.type === 'color') event.preventDefault();
      else if (event instanceof MouseEvent && control instanceof HTMLInputElement && control.type === 'checkbox') {
        control.checked = !control.checked;
      }
    };

    // Tab (moveFieldFocus, or the page's own order) moves the focus while its
    // key is handled; the flag lasts until that is done.
    let tabbing = false;
    let tabTimer = 0;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Tab') return;
      tabbing = true;
      window.clearTimeout(tabTimer);
      tabTimer = window.setTimeout(() => { tabbing = false; }, 0);
    };
    const onFocusIn = (event: FocusEvent) => {
      const target = event.target as Element | null;
      const field = bodyControl(target, host);
      if (tabbing && target instanceof HTMLElement && host.contains(target) && target.matches('.bio-node-results button')) {
        // The browser scrolls the canvas to it, and React Flow takes that back: only then can be seen where it is.
        requestAnimationFrame(() => {
          if (document.activeElement === target && !inSight(target, host)) reveal(target);
        });
      }
      if (!field || inSight(field, host)) return;
      if (tabbing && reveal(field)) return;
      field.blur();
    };

    const onViewChange = () => {
      const field = focusedField();
      if (field && !inSight(field, host, store.getState().transform)) field.blur();
    };
    const unsubscribe = store.subscribe((state, previous) => {
      if (state.transform !== previous.transform) onViewChange();
    });
    const resize = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(onViewChange);
    resize?.observe(host);

    document.addEventListener('pointerdown', onPointerDown, true);
    document.addEventListener('mousedown', onMouseDown, true);
    document.addEventListener('click', onClick, true);
    document.addEventListener('keydown', onKeyDown, true);
    // After React has handled the focus, so the field sees its focus before the blur that ends it.
    document.addEventListener('focusin', onFocusIn);
    return () => {
      document.removeEventListener('pointerdown', onPointerDown, true);
      document.removeEventListener('mousedown', onMouseDown, true);
      document.removeEventListener('click', onClick, true);
      document.removeEventListener('keydown', onKeyDown, true);
      document.removeEventListener('focusin', onFocusIn);
      window.clearTimeout(tabTimer);
      resize?.disconnect();
      unsubscribe();
    };
  }, [hostRef, store, rf]);
}
