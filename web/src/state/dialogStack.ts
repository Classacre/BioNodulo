// Dialog stacking registry.
//
// Two lists, both in mount order:
//   - the ids of the surfaces drawn with a backdrop (Dialog, FullscreenOverlay
//     and the few modals that take a place with useDialogStackPlace), so their
//     z-index can ladder up from the --z-modal token: each new one renders
//     above the previous one
//   - modal layers: every open surface that traps focus (the shared Dialog and
//     the other modals built on useFocusTrap). The newest layer owns the
//     keyboard wherever focus happens to be: Escape closes it and only it, Tab
//     cycles inside it, keys aimed at the page behind it never reach that page,
//     and focus that lands behind it is brought back. A key aimed at the body
//     (focus lost, or a click on text inside the layer) is kept from the page
//     too, but other than Escape and Tab it keeps its default action, so copy
//     and keyboard scrolling work, and it does not move focus. When it closes,
//     focus returns to where it was before it opened, or into the layer below.
//
// The store is intentionally module-scoped — there is exactly one active
// dialog stack per app, and the Dialog component reads/writes it from its
// lifecycle hooks.

type Listener = () => void;
const stack: string[] = [];
const listeners = new Set<Listener>();

function emit(): void {
  listeners.forEach(listener => {
    try { listener(); } catch { /* ignore */ }
  });
}

export function pushDialog(id: string): void {
  if (stack.includes(id)) return;
  stack.push(id);
  emit();
}

export function popDialog(id: string): void {
  const index = stack.indexOf(id);
  if (index === -1) return;
  stack.splice(index, 1);
  emit();
}

/** Whether anything with a backdrop is open: a dialog, a question. */
export function dialogIsOpen(): boolean {
  return stack.length > 0;
}

export function isTopDialog(id: string): boolean {
  return stack[stack.length - 1] === id;
}

function dialogDepth(id: string): number {
  const index = stack.indexOf(id);
  return index === -1 ? 0 : index;
}

/** A CSS z-index: the modal layer of the z-index tokens (styles/tokens.css), plus the depth on the stack. */
export function dialogZIndex(id: string): string {
  return `calc(var(--z-modal, 1000) + ${dialogDepth(id)})`;
}

export function subscribeDialogStack(listener: Listener): () => void {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}

const FOCUSABLE_SELECTOR = [
  'a[href]:not([tabindex="-1"])',
  'button:not([disabled]):not([tabindex="-1"])',
  'input:not([disabled]):not([type="hidden"]):not([tabindex="-1"])',
  'select:not([disabled]):not([tabindex="-1"])',
  'textarea:not([disabled]):not([tabindex="-1"])',
  '[tabindex]:not([tabindex="-1"])',
  '[contenteditable="true"]:not([tabindex="-1"])',
].join(',');

// Surfaces that can sit above a modal layer: menus, lists, other dialogs. One
// that opens after the layer did was opened from it, or on top of it (a
// confirmation), and keeps its focus and its own Escape. One that was already
// open when the layer opened lies behind it, under the backdrop.
const POPUP_SELECTOR = [
  '[role="dialog"]',
  '[role="alertdialog"]',
  '[aria-modal="true"]',
  '[role="menu"]',
  '[role="listbox"]',
  '[data-overlay="true"]',
].join(',');

// Rendered, so it can take focus. A fixed-position control (the close and
// arrow buttons of a full-window preview) has no offsetParent, but it has a box.
function isRendered(el: HTMLElement): boolean {
  return el.offsetParent !== null || el.getClientRects().length > 0;
}

export function getFocusable(container: HTMLElement): HTMLElement[] {
  return Array.from(container.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR))
    .filter(el => !el.hasAttribute('inert') && isRendered(el));
}

export interface ModalLayer {
  readonly container: HTMLElement;
}

interface LayerState extends ModalLayer {
  /** Read on every press, so the owner can change it without re-registering. */
  readonly escape: () => (() => void) | undefined;
  readonly earlierPopups: ReadonlySet<Element>;
  lastFocused: HTMLElement | null;
}

const layers: LayerState[] = [];
let refocusing = false;

function topLayer(): LayerState | undefined {
  return layers[layers.length - 1];
}

type Place = 'inside' | 'above' | 'behind';

function placeOf(layer: LayerState, target: Element): Place {
  if (layer.container.contains(target)) return 'inside';
  if (layers.some(other => other !== layer && other.container.contains(target))) return 'behind';
  const popup = target.closest(POPUP_SELECTOR);
  return popup && !layer.earlierPopups.has(popup) ? 'above' : 'behind';
}

function focusLayer(layer: LayerState, preventScroll = true): void {
  const { container, lastFocused } = layer;
  const target = lastFocused && lastFocused.isConnected && container.contains(lastFocused) && !lastFocused.matches(':disabled')
    ? lastFocused
    : getFocusable(container)[0] ?? container;
  if (target === container && !container.hasAttribute('tabindex')) container.setAttribute('tabindex', '-1');
  refocusing = true;
  try {
    target.focus({ preventScroll });
  } finally {
    refocusing = false;
  }
}

function cycleFocus(layer: LayerState, event: KeyboardEvent, fromOutside: boolean): void {
  const focusable = getFocusable(layer.container);
  if (focusable.length === 0) {
    event.preventDefault();
    focusLayer(layer);
    return;
  }
  const first = focusable[0];
  const last = focusable[focusable.length - 1];
  const active = document.activeElement;
  if (event.shiftKey) {
    if (fromOutside || active === first) {
      event.preventDefault();
      last.focus();
    }
  } else if (fromOutside || active === last) {
    event.preventDefault();
    first.focus();
  }
}

// An input method uses Escape to cancel its own composition.
function isComposing(event: KeyboardEvent): boolean {
  return event.isComposing || event.keyCode === 229;
}

// Capture phase: a key aimed behind the top layer (focus left on the button
// that opened it, or lost to the page body) belongs to the layer, before any
// handler of the page behind can act on it. Focus lands on the body also when
// the user clicks text or an empty area inside the layer, so a key aimed at the
// body other than Escape and Tab keeps its default action (copying the
// selection, scrolling the clicked area) and does not move focus; only the
// page's own listeners are kept from it.
function onKeyDownCapture(event: KeyboardEvent): void {
  const layer = topLayer();
  if (!layer || !(event.target instanceof Element) || isComposing(event)) return;
  if (placeOf(layer, event.target) !== 'behind') return;
  event.stopPropagation();
  if (event.key === 'Tab') {
    cycleFocus(layer, event, true);
    return;
  }
  const focusLost = event.target === document.body || event.target === document.documentElement;
  if (focusLost && event.key !== 'Escape') return;
  event.preventDefault();
  const close = event.key === 'Escape' && !event.repeat ? layer.escape() : undefined;
  if (close) close();
  else focusLayer(layer);
}

// Bubble phase, on the document: a key pressed inside the top layer reaches
// the layer after its own fields (React handles them below the document), so
// one that uses Escape itself (clearing a list, cancelling an edit) claims it
// with preventDefault and the layer stays open. An Escape that closes the
// layer stops there: window listeners of the page behind (a panel that folds
// on Escape, the key bindings) never see it.
function onKeyDown(event: KeyboardEvent): void {
  const layer = topLayer();
  if (!layer || event.defaultPrevented || !(event.target instanceof Element) || isComposing(event)) return;
  if (placeOf(layer, event.target) !== 'inside') return;
  if (event.key === 'Tab') {
    cycleFocus(layer, event, false);
    return;
  }
  if (event.key !== 'Escape' || event.repeat) return;
  const close = layer.escape();
  if (!close) return;
  event.preventDefault();
  event.stopPropagation();
  close();
}

function onFocusIn(event: FocusEvent): void {
  const layer = topLayer();
  if (!layer || refocusing || !(event.target instanceof HTMLElement)) return;
  const place = placeOf(layer, event.target);
  if (place === 'inside') layer.lastFocused = event.target;
  else if (place === 'behind') focusLayer(layer);
}

/**
 * Register an open modal surface as the new top layer. `escape` is asked on
 * each Escape press for the function that closes the layer; returning
 * undefined keeps it open (a dialog that cannot be dismissed).
 */
export function openModalLayer(container: HTMLElement, escape: () => (() => void) | undefined): ModalLayer {
  const layer: LayerState = {
    container,
    escape,
    earlierPopups: new Set(document.querySelectorAll(POPUP_SELECTOR)),
    lastFocused: null,
  };
  if (layers.length === 0) {
    window.addEventListener('keydown', onKeyDownCapture, true);
    document.addEventListener('keydown', onKeyDown);
    document.addEventListener('focusin', onFocusIn);
  }
  layers.push(layer);
  return layer;
}

/** Focus the layer's first focusable element (or the layer) if it is on top. */
export function focusModalLayer(layer: ModalLayer): void {
  if (topLayer() === layer) focusLayer(layer as LayerState, false);
}

/**
 * Remove a layer. When it was on top, focus goes back to `returnFocusTo` (what
 * had focus when it opened) if that still exists and is not behind the layer
 * now on top; otherwise into that layer.
 */
export function closeModalLayer(layer: ModalLayer, returnFocusTo: HTMLElement | null): void {
  const index = layers.indexOf(layer as LayerState);
  if (index === -1) return;
  const wasTop = index === layers.length - 1;
  layers.splice(index, 1);
  if (layers.length === 0) {
    window.removeEventListener('keydown', onKeyDownCapture, true);
    document.removeEventListener('keydown', onKeyDown);
    document.removeEventListener('focusin', onFocusIn);
  }
  if (!wasTop) return;
  const below = topLayer();
  if (returnFocusTo?.isConnected && (!below || placeOf(below, returnFocusTo) !== 'behind')) {
    returnFocusTo.focus({ preventScroll: true });
  } else if (below) {
    focusLayer(below);
  }
}

export function hasOpenModalLayer(): boolean {
  return layers.length > 0;
}
