// Typing that arrives between "open node search" and the moment the Nodes
// panel's search box exists. The panel is loaded on demand, so the first
// Ctrl+2 or Ctrl+F of a session can take a moment to show it; what the user
// types meanwhile is kept here and becomes the panel's initial query.

// Stop capturing after this long, so a panel that never opens cannot keep
// eating keys. What was typed until then stays for the panel.
const CAPTURE_TIMEOUT_MS = 4000;

let panelMounted = false;
let typed = '';
let stopCapture: (() => void) | null = null;

/** The Nodes panel's search box is on screen (or not); while it is, nothing is captured. */
export function setNodeSearchMounted(mounted: boolean): void {
  panelMounted = mounted;
}

/** A key aimed at a field of its own (a dialog's input, an editable cell) is that field's. */
function isTextTarget(target: EventTarget | null): boolean {
  return target instanceof HTMLElement
    && (target instanceof HTMLInputElement || target instanceof HTMLTextAreaElement || target.isContentEditable);
}

/** Keeps printable keystrokes until the Nodes panel takes them; a no-op while the panel is open. */
export function captureNodeSearchTyping(): void {
  if (panelMounted || stopCapture || typeof window === 'undefined') return;
  typed = '';
  const onKeyDown = (event: KeyboardEvent) => {
    if (event.ctrlKey || event.metaKey || event.altKey || event.isComposing || isTextTarget(event.target)) return;
    if (event.key.length === 1) typed += event.key;
    else if (event.key === 'Backspace') typed = typed.slice(0, -1);
    else return;
    event.preventDefault();
    event.stopPropagation();
  };
  window.addEventListener('keydown', onKeyDown, true);
  const timer = window.setTimeout(() => stopCapture?.(), CAPTURE_TIMEOUT_MS);
  stopCapture = () => {
    window.removeEventListener('keydown', onKeyDown, true);
    window.clearTimeout(timer);
    stopCapture = null;
  };
}

/** Ends any capture and returns what was typed during it, once ('' when nothing was). */
export function takeNodeSearchTyping(): string {
  const text = typed;
  typed = '';
  stopCapture?.();
  return text;
}
