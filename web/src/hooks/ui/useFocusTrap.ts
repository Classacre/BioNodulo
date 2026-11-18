import { useLayoutEffect, useRef, type RefObject } from 'react';
import { closeModalLayer, focusModalLayer, openModalLayer } from '../../state/dialogStack';

/**
 * Make `containerRef` the top modal layer while `active` is true (see
 * state/dialogStack): Escape calls `onEscape` wherever focus is, Tab and
 * Shift+Tab wrap inside the container, and focus that strays behind it is
 * brought back. On activation, focus moves into the container (first
 * focusable element, or the container itself) unless the dialog already placed
 * it inside, e.g. on its search field or primary button. When the trap is
 * released (active flips to false or the component unmounts), focus is
 * restored to whichever element had it before.
 */
export function useFocusTrap(
  containerRef: RefObject<HTMLElement | null>,
  active: boolean,
  onEscape?: () => void,
): void {
  // Keep the escape handler in a ref so a parent re-render (which hands us a
  // fresh callback identity) does not re-run the trap effect: the cleanup
  // restores focus to whatever was focused before the dialog opened, which
  // used to steal focus from the dialog's inputs on every keystroke.
  const escapeRef = useRef(onEscape);
  useLayoutEffect(() => {
    escapeRef.current = onEscape;
  }, [onEscape]);

  // What had focus when the trap became active. Kept until it is released:
  // React may run the effect again while the dialog stays open (StrictMode
  // does in development), and by then focus has passed through the layer
  // below, which is not where it should return.
  const returnFocusRef = useRef<HTMLElement | null | undefined>(undefined);

  // A layout effect registers the layer in the same commit that mounts the
  // dialog, before the browser can paint it: a key pressed the moment the
  // dialog appears (a lazily loaded one, opened from a menu) already reaches it.
  useLayoutEffect(() => {
    if (!active) {
      returnFocusRef.current = undefined;
      return;
    }
    const container = containerRef.current;
    if (!container) return;
    if (returnFocusRef.current === undefined) {
      const focused = document.activeElement;
      returnFocusRef.current = focused instanceof HTMLElement && !container.contains(focused) ? focused : null;
    }
    const returnFocusTo = returnFocusRef.current;
    const layer = openModalLayer(container, () => escapeRef.current);

    // Deferred so the dialog's own effects can place focus inside first.
    const initialTimer = window.setTimeout(() => {
      if (!container.contains(document.activeElement)) focusModalLayer(layer);
    }, 0);

    return () => {
      window.clearTimeout(initialTimer);
      closeModalLayer(layer, returnFocusTo);
    };
  }, [active, containerRef]);
}
