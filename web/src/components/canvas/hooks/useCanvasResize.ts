// The view when the canvas changes size or a panel comes to lie over it: a
// panel docking beside it or lying over it (a narrow window), the console, the
// window itself. Where the camera goes is cameraAfterResize's rule; the
// watcher (canvasResizeWatch.ts, loaded once the canvas is on screen) notices
// the change, knows what the person works on and holds the move while a
// gesture is under way. A node being dragged, a link being drawn, a selection
// box, a field being typed in or a Quick Add a released link just opened
// would otherwise have the canvas move under the pointer or the caret: the
// move waits until the gesture ends, and then a frame longer, so React Flow
// has settled the drop target of a link before the view moves.
import { useEffect, useRef, type RefObject } from 'react';
import { useReactFlow, useStoreApi } from '@xyflow/react';
import type { Box } from '../../../utils/cameraPolicy';

interface ResizeInput {
  hostRef: RefObject<HTMLDivElement | null>;
  /** The "Lock viewport" setting: a locked view does not move. */
  locked: boolean;
  /** A frame of a workflow being opened is waiting: it places the camera itself. */
  framePending: () => boolean;
  /** The measured boxes (flow coordinates) of the nodes with these ids, or of every node. */
  measuredBoxes: (ids?: readonly string[]) => Box[];
  /** The selected nodes and frames. */
  selectedIds: RefObject<Set<string>>;
}

export function useCanvasResize({ hostRef, locked, framePending, measuredBoxes, selectedIds }: ResizeInput): void {
  const rf = useReactFlow();
  const store = useStoreApi();
  const latest = useRef({ locked, framePending, measuredBoxes, selectedIds });
  latest.current = { locked, framePending, measuredBoxes, selectedIds };

  useEffect(() => {
    const host = hostRef.current;
    if (!host || typeof ResizeObserver === 'undefined') return;
    let stop: (() => void) | null = null;
    let gone = false;
    void import('./canvasResizeWatch').then(({ watchCanvasResize }) => {
      if (gone) return;
      stop = watchCanvasResize({
        host, rf, store,
        inputs: () => ({ ...latest.current, selectedIds: latest.current.selectedIds.current ?? new Set<string>() }),
      });
    });
    return () => {
      gone = true;
      stop?.();
    };
  }, [rf, store, hostRef]);
}
