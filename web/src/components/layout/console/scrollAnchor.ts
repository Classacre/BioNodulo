import { useCallback, useLayoutEffect, useRef, type RefObject } from 'react';

/**
 * Whether the engine itself keeps what is on screen in place when something is
 * inserted above it. WebKit does not (the desktop app on macOS and Linux,
 * Safari); everywhere else a second correction would move the view twice.
 */
function engineAnchors(): boolean {
  return typeof CSS !== 'undefined' && typeof CSS.supports === 'function' && CSS.supports('overflow-anchor', 'auto');
}

interface Anchor {
  /** The first line in view, then the node and the run around it, in case the line leaves the buffer. */
  marks: { element: Element; offset: number }[];
  scrollTop: number;
  width: number;
}

const LEVELS = ['.console-log-group', '.console-log-node-group', '.console-log-line'];

function offsetIn(body: HTMLElement, element: Element): number {
  return element.getBoundingClientRect().top - body.getBoundingClientRect().top;
}

function readAnchor(body: HTMLElement): Anchor {
  const marks: Anchor['marks'] = [];
  const top = body.getBoundingClientRect().top;
  let scope: Element | undefined = body;
  for (const level of LEVELS) {
    scope = Array.from(scope.querySelectorAll(level)).find(element => element.getBoundingClientRect().bottom > top);
    if (!scope) break;
    marks.unshift({ element: scope, offset: offsetIn(body, scope) });
  }
  return { marks, scrollTop: body.scrollTop, width: body.clientWidth };
}

/**
 * Keeps the log line the person reads where it is when a newer run's group or
 * its lines appear above it, in engines that do not do so themselves.
 * `following` is true while the console scrolls with the output instead.
 * Returns what the body's scroll handler calls.
 */
export function useScrollAnchor(bodyRef: RefObject<HTMLElement | null>, following: RefObject<boolean>): () => void {
  const anchor = useRef<Anchor | null>(null);

  const note = useCallback(() => {
    const body = bodyRef.current;
    // At the very top nothing is held, as in the engines that anchor themselves.
    anchor.current = body && body.scrollTop > 0 && !following.current && !engineAnchors() ? readAnchor(body) : null;
  }, [bodyRef, following]);

  // After every render, not only a new line: opening a group above, or a line
  // leaving the full buffer, moves the view as well.
  useLayoutEffect(() => {
    const body = bodyRef.current;
    const before = anchor.current;
    // A view that was scrolled or resized since is where the person, or View
    // log, put it: it is noted again, not moved back.
    if (body && before && !following.current && body.scrollTop === before.scrollTop && body.clientWidth === before.width) {
      const mark = before.marks.find(({ element }) => body.contains(element));
      const moved = mark ? offsetIn(body, mark.element) - mark.offset : 0;
      if (moved !== 0) body.scrollTop += moved;
    }
    note();
  });

  return note;
}
