import { eventKeybindingForms, getKeybindingsSnapshot, type KeybindingRecord } from '../state/keybindings';
import { hasOpenOverlay } from '../state/overlays';
import { getCommandContext } from './context';
import { executeCommand, getCommand, isCommandVisible } from './registry';

/** The text field a key press (or a pointer press) was aimed at, or null when it was not aimed at one. */
export function editableTarget(target: EventTarget | null): HTMLElement | null {
  if (!(target instanceof HTMLElement)) return null;
  const tag = target.tagName.toLowerCase();
  const editable = tag === 'input'
    || tag === 'textarea'
    || tag === 'select'
    || target.isContentEditable
    || target.closest('[contenteditable="true"]') !== null;
  return editable ? target : null;
}

let indexedSnapshot: KeybindingRecord[] | null = null;
let index = new Map<string, string[]>();

// binding -> command ids. When two commands share a binding, the one the user
// bound by hand comes first: they asked for that key to do that.
function bindingIndex(): Map<string, string[]> {
  const records = getKeybindingsSnapshot();
  if (records === indexedSnapshot) return index;
  const chosen = new Map<string, string[]>();
  const defaults = new Map<string, string[]>();
  for (const record of records) {
    const target = record.binding && record.binding !== record.defaultBinding ? chosen : defaults;
    for (const binding of record.bindings) {
      const ids = target.get(binding);
      if (ids) ids.push(record.id);
      else target.set(binding, [record.id]);
    }
  }
  for (const [binding, ids] of defaults) {
    const first = chosen.get(binding);
    if (first) first.push(...ids);
    else chosen.set(binding, ids);
  }
  indexedSnapshot = records;
  index = chosen;
  return index;
}

/**
 * The command a key press should run, or null. A binding is skipped, and the
 * key left to the browser, when its command is hidden in this context, when a
 * text field has focus (unless the command opted in for that field), or when
 * its scope does not match: modal bindings need an open overlay, everything
 * else needs none, so a shortcut never acts on the editor underneath a dialog.
 */
function resolveCommand(event: KeyboardEvent): string | null {
  const ctx = getCommandContext();
  if (!ctx) return null;
  const bindings = bindingIndex();
  let field: HTMLElement | null | undefined;
  let overlayOpen: boolean | undefined;
  for (const form of eventKeybindingForms(event)) {
    for (const id of bindings.get(form) ?? []) {
      const command = getCommand(id);
      if (!command || !isCommandVisible(command, ctx)) continue;
      if (command.allowInInputs !== true) {
        if (field === undefined) field = editableTarget(event.target);
        if (field && !(command.allowInInputs && command.allowInInputs(field))) continue;
      }
      overlayOpen ??= hasOpenOverlay();
      if ((command.scope === 'modal') !== overlayOpen) continue;
      return id;
    }
  }
  return null;
}

let pendingClipboard: (() => void) | null = null;

/**
 * Runs `id` from the clipboard event the key press is about to fire. The
 * browser fires it while it handles the key, before any task queued now; an
 * engine that fires none (no text selected, on some platforms) gets the
 * command run without it, from the queued task.
 */
function runFromClipboardEvent(id: string, type: 'copy' | 'cut' | 'paste'): void {
  pendingClipboard?.();
  const onEvent = (event: Event) => {
    stop();
    void executeCommand(id, { clipboardEvent: event });
  };
  const timer = window.setTimeout(() => {
    stop();
    void executeCommand(id);
  }, 0);
  const stop = () => {
    window.removeEventListener(type, onEvent, true);
    window.clearTimeout(timer);
    if (pendingClipboard === stop) pendingClipboard = null;
  };
  window.addEventListener(type, onEvent, true);
  pendingClipboard = stop;
}

function onKeyDown(event: KeyboardEvent): void {
  const id = resolveCommand(event);
  if (!id) return;
  const command = getCommand(id);
  if (command?.clipboardEvent) {
    if (!(event.repeat && command.allowRepeat === false)) runFromClipboardEvent(id, command.clipboardEvent);
    return;
  }
  // The key belongs to the command from here on, also when it is disabled or
  // ignoring auto-repeat: Ctrl+R must not reload the page mid-run.
  event.preventDefault();
  if (event.repeat && command?.allowRepeat === false) return;
  void executeCommand(id);
}

let users = 0;

/**
 * Start dispatching key presses to commands. There is one listener on the
 * window no matter how many callers start the service; it is removed when the
 * last one stops.
 */
export function startKeybindingService(): () => void {
  if (typeof window === 'undefined') return () => undefined;
  if (users === 0) window.addEventListener('keydown', onKeyDown);
  users += 1;
  let stopped = false;
  return () => {
    if (stopped) return;
    stopped = true;
    users -= 1;
    if (users === 0) {
      window.removeEventListener('keydown', onKeyDown);
      pendingClipboard?.();
    }
  };
}
