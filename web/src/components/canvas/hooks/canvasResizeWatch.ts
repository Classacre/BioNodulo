// Watches the canvas for changes of its size and of what lies over it, and
// moves the view by cameraAfterResize's rule, holding the move while a gesture
// is under way (see useCanvasResize). Loaded once the canvas is on screen.
import type { ReactFlowInstance, useStoreApi } from '@xyflow/react';
import { getDefaultStore } from 'jotai';
import { quickAddAtom } from '../../../features/canvasInput/quickAdd';
import { shellLayoutAtom } from '../../../features/layout/shellLayout';
import type { Box } from '../../../utils/cameraPolicy';
import { boxOnCanvas, freeArea, inFreeArea, measureCanvasCover } from '../../../utils/canvasFreeArea';
import { cameraAfterResize, type CanvasFrame } from '../../../utils/resizeCamera';
import { editedNodeId } from '../editedField';

interface Snapshot {
  frame: CanvasFrame;
  window: { width: number; height: number };
}

export interface ResizeWatch {
  host: HTMLElement;
  rf: ReactFlowInstance;
  store: ReturnType<typeof useStoreApi>;
  /** The latest of what the canvas says: whether the view is locked, a frame waits, the measured boxes, the selection. */
  inputs: () => {
    locked: boolean;
    framePending: () => boolean;
    measuredBoxes: (ids?: readonly string[]) => Box[];
    selectedIds: ReadonlySet<string>;
  };
}

function union(boxes: readonly Box[]): Box | null {
  if (boxes.length === 0) return null;
  const left = Math.min(...boxes.map(box => box.x));
  const top = Math.min(...boxes.map(box => box.y));
  return {
    x: left,
    y: top,
    width: Math.max(...boxes.map(box => box.x + box.width)) - left,
    height: Math.max(...boxes.map(box => box.y + box.height)) - top,
  };
}

/** Starts watching; the returned function stops it. */
export function watchCanvasResize({ host, rf, store, inputs }: ResizeWatch): () => void {
  const jotai = getDefaultStore();

  const snapshot = (): Snapshot => {
    const rect = host.getBoundingClientRect();
    return {
      frame: { origin: { x: rect.left, y: rect.top }, cover: measureCanvasCover(host) },
      window: { width: window.innerWidth, height: window.innerHeight },
    };
  };
  const withIsland = (shot: Snapshot, bottom: number): Snapshot => ({
    ...shot,
    frame: { ...shot.frame, cover: { ...shot.frame.cover, edges: { ...shot.frame.cover.edges, bottom } } },
  });
  const laidOut = (shot: Snapshot) => host.clientWidth > 0 && host.clientHeight > 0 && shot.frame.cover.width > 0;
  // The island grows and shrinks with a message, which is not a change of the
  // canvas and moves nothing. So the frame before a change is taken with the
  // island as it is now (it sits at a fixed distance above the canvas bottom):
  // else a message that opened or closed it since the last change would move
  // the view when a panel opens.
  const changed = (a: Snapshot, b: Snapshot) => a.frame.origin.x !== b.frame.origin.x || a.frame.origin.y !== b.frame.origin.y
    || a.frame.cover.width !== b.frame.cover.width || a.frame.cover.height !== b.frame.cover.height
    || a.frame.cover.edges.left !== b.frame.cover.edges.left || a.frame.cover.edges.right !== b.frame.cover.edges.right;

  // What the person works on: the node being edited, else the selection.
  const focus = (): Box | null => {
    const edited = editedNodeId(host);
    return union(inputs().measuredBoxes(edited ? [edited] : Array.from(inputs().selectedIds)));
  };
  // The ids of the nodes wholly in the free area of `shot` as the view is now.
  const shownIn = (shot: Snapshot): string[] => {
    const area = freeArea(shot.frame.cover);
    const camera = rf.getViewport();
    const { nodeLookup } = store.getState();
    const ids: string[] = [];
    for (const [id, node] of nodeLookup) {
      const { width, height } = node.measured ?? {};
      if (node.hidden || !width || !height || node.type === 'group') continue;
      if (inFreeArea(area, boxOnCanvas({ ...node.internals.positionAbsolute, width, height }, camera))) ids.push(id);
    }
    return ids;
  };
  // The nodes a move held during a gesture may still count as shown. `hold.before`
  // has the island as it was when `hold.shown` was taken and `base` is the same
  // frame with the island as it is now, both read under the same camera: what
  // differs is only what the island has come to cover or has uncovered. Those
  // nodes leave or join the list; every other held node stays as it was held, so
  // a node panned or dragged out of sight during the gesture is treated as ever.
  const heldShown = (hold: { before: Snapshot; shown: string[] }, base: Snapshot): string[] => {
    const was = new Set(shownIn(hold.before));
    const now = shownIn(base);
    const inSight = new Set(now);
    return [...hold.shown.filter(id => inSight.has(id) || !was.has(id)), ...now.filter(id => !was.has(id) && !hold.shown.includes(id))];
  };
  const busy = (): boolean => {
    const state = store.getState();
    if (state.connection.inProgress || state.userSelectionActive || state.paneDragging) return true;
    for (const node of state.nodeLookup.values()) if (node.dragging) return true;
    return editedNodeId(host) !== null || jotai.get(quickAddAtom) !== null;
  };

  const apply = (before: Snapshot, after: Snapshot, shownIds: readonly string[]) => {
    const camera = rf.getViewport();
    const target = cameraAfterResize({
      before: before.frame,
      after: after.frame,
      camera,
      windowResized: before.window.width !== after.window.width || before.window.height !== after.window.height,
      shown: inputs().measuredBoxes(shownIds),
      focus: focus(),
      minZoom: store.getState().minZoom,
    });
    if (target.x !== camera.x || target.y !== camera.y) void rf.setViewport(target);
  };

  let last = snapshot();
  // A change that came during a gesture: the canvas as it was before it, and what it showed then.
  let held: { before: Snapshot; shown: string[] } | null = null;
  let waiting = 0;

  // A held move is made in the first frame in which no gesture is under
  // way: after the handlers of the release (a link's drop, a Quick Add it
  // opens) have run.
  const waitForRelease = () => {
    if (waiting) return;
    waiting = requestAnimationFrame(() => {
      waiting = 0;
      if (!held) return;
      if (busy()) {
        waitForRelease();
        return;
      }
      const hold = held;
      held = null;
      last = snapshot();
      const base = withIsland(hold.before, last.frame.cover.edges.bottom);
      if (!inputs().framePending() && !inputs().locked) apply(base, last, heldShown(hold, base));
    });
  };

  const onChange = () => {
    const next = snapshot();
    if (!changed(last, next)) return;
    const wasLaidOut = laidOut(last);
    const before = withIsland(held?.before ?? last, next.frame.cover.edges.bottom);
    const shown = held ? heldShown(held, before) : (wasLaidOut ? shownIn(before) : []);
    last = next;
    if (!wasLaidOut || !laidOut(next) || inputs().framePending() || inputs().locked) {
      held = null;
      return;
    }
    if (busy()) {
      if (!held) held = { before, shown };
      waitForRelease();
      return;
    }
    held = null;
    apply(before, next, shown);
  };

  const observer = new ResizeObserver(onChange);
  observer.observe(host);
  // A panel that lies over the canvas leaves its size alone: the layout says so.
  const stopLayout = jotai.sub(shellLayoutAtom, () => requestAnimationFrame(onChange));
  return () => {
    observer.disconnect();
    stopLayout();
    if (waiting) cancelAnimationFrame(waiting);
  };
}
