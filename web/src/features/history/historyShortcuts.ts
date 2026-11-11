import { useGlobalShortcut } from '../../hooks/ui/useKeybindings';

/** Keyboard undo/redo for the canvas: Ctrl+Z, Ctrl+Y and Ctrl+Shift+Z by default, all remappable. */
export function useHistoryShortcuts(undo: () => void, redo: () => void) {
  useGlobalShortcut('canvas.undo', undo);
  useGlobalShortcut('canvas.redo', redo);
  useGlobalShortcut('canvas.redoAlternate', redo);
}
