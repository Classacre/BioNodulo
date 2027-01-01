// Watches the canvas for changes of its size and of what lies over it, and
// moves the view by cameraAfterResize's rule, holding the move while a gesture
// is under way (see useCanvasResize). Loaded once the canvas is on screen.
import type { InternalNode, ReactFlowInstance, useStoreApi } from '@xyflow/react';
import { getDefaultStore } from 'jotai';
import { quickAddAtom } from '../../../features/canvasInput/quickAdd';
import { shellLayoutAtom } from '../../../features/layout/shellLayout';
import type { Box } from '../../../utils/cameraPolicy';
import { boxInFlow, boxOnCanvas, freeArea, inFreeArea, measureCanvasCover, overlaps } from '../../../utils/canvasFreeArea';
import { cameraAfterResize, panelArea, type CanvasFrame } from '../../../utils/resizeCamera';
import { editedNodeId } from '../editedField';
import { PARTLY_IN_SIGHT } from './panelCameraChoice';
import { nudgeIsWaiting } from './useNodeChanges';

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

let gesture = () => false;
/** Whether a step is being moved, a link or a selection box drawn, or Quick Add open, on the canvas on screen. */
export const canvasGesture = (): boolean => gesture() || nudgeIsWaiting();

/**
 * How much of a frame counts as in sight: its title band, from the frame's top
 * to just below its title (.bio-group-node-label: 6 above, a 16 line, 6 below),
 * in flow units. The rest of a frame holds nodes, which count on their own.
 * The overlay rule's FRAME_HEADER (features/layout/canvasOverlayRule.ts) is
 * the same top of a frame as a fixed 40 canvas pixels, the reach of a press on
 * the title: at a zoom up to 40/28 it holds this whole band.
 */
const FRAME_TITLE_BAND = 28;

/**
 * The box (flow coordinates) a node counts with: a frame's title band, as wide
 * as its title is drawn (`titleWidth`, canvas pixels; it starts 10 in, and a
 * frame without one counts across its whole width), any other node's measured box.
 */
function countedBox(node: InternalNode, titleWidth: number | undefined, zoom: number): Box | null {
  const { width, height } = node.measured ?? {};
  if (node.hidden || !width || !height) return null;
  const { x, y } = node.internals.positionAbsolute;
  if (node.type !== 'group') return { x, y, width, height };
  return { x, y, width: titleWidth === undefined ? width : Math.min(width, 20 + titleWidth / zoom), height: Math.min(height, FRAME_TITLE_BAND) };
}

/** The part of `box` that lies inside `rect`. */
function clip(box: Box, rect: Box): Box {
  const x = Math.max(box.x, rect.x);
  const y = Math.max(box.y, rect.y);
  return { x, y, width: Math.min(box.x + box.width, rect.x + rect.width) - x, height: Math.min(box.y + box.height, rect.y + rect.height) - y };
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
    // The minimap's corner comes marked: it gives way to nodes itself (see panelArea).
    const cover = measureCanvasCover(host);
    return {
      frame: { origin: { x: rect.left, y: rect.top }, cover },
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
  // The boxes the nodes count with, by id, as the view is now (see countedBox).
  const counted = (ids?: readonly string[]): Map<string, Box> => {
    const { nodeLookup } = store.getState();
    const { zoom } = rf.getViewport();
    const titles = new Map(Array.from(host.querySelectorAll('.react-flow__node-group'), frame => [
      frame.getAttribute('data-id'), frame.querySelector('.bio-group-node-label')?.getBoundingClientRect().width,
    ]));
    const boxes = new Map<string, Box>();
    for (const id of ids ?? nodeLookup.keys()) {
      const node = nodeLookup.get(id);
      const box = node && countedBox(node, titles.get(id), zoom);
      if (box) boxes.set(id, box);
    }
    return boxes;
  };
  // The ids of the nodes and frame titles wholly in the free area of `shot` as the view is now.
  const shownIn = (shot: Snapshot): string[] => {
    const area = panelArea(shot.frame.cover);
    const camera = rf.getViewport();
    return Array.from(counted()).filter(([, box]) => inFreeArea(area, boxOnCanvas(box, camera))).map(([id]) => id);
  };
  // The parts in the free area of `shot` of the nodes (frames apart) that lie
  // only partly in it, as the view is now: under the owner's choice 'hold' a
  // pan does not push them further out of sight.
  const partlyIn = (shot: Snapshot): Box[] => {
    if (PARTLY_IN_SIGHT !== 'hold') return [];
    const { rect } = freeArea(shot.frame.cover);
    const camera = rf.getViewport();
    const { nodeLookup } = store.getState();
    const parts: Box[] = [];
    for (const [id, box] of counted()) {
      const onCanvas = boxOnCanvas(box, camera);
      if (nodeLookup.get(id)?.type === 'group' || !overlaps(onCanvas, rect) || inFreeArea({ rect, obstacles: [] }, onCanvas)) continue;
      parts.push(boxInFlow(clip(onCanvas, rect), camera));
    }
    return parts;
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
  const moving = (): boolean => {
    const state = store.getState();
    if (state.connection.inProgress || state.userSelectionActive || state.paneDragging) return true;
    for (const node of state.nodeLookup.values()) if (node.dragging || node.resizing) return true;
    return jotai.get(quickAddAtom) !== null;
  };
  const busy = (): boolean => moving() || editedNodeId(host) !== null;
  gesture = moving;

  const apply = (before: Snapshot, after: Snapshot, shownIds: readonly string[], partly: readonly Box[]) => {
    const camera = rf.getViewport();
    const target = cameraAfterResize({
      before: before.frame,
      after: after.frame,
      camera,
      windowResized: before.window.width !== after.window.width || before.window.height !== after.window.height,
      shown: Array.from(counted(shownIds).values()),
      partly,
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
      if (!inputs().framePending() && !inputs().locked) apply(base, last, heldShown(hold, base), partlyIn(base));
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
    apply(before, next, shown, partlyIn(before));
  };

  const observer = new ResizeObserver(onChange);
  observer.observe(host);
  // A panel that lies over the canvas leaves its size alone: the layout says so.
  const stopLayout = jotai.sub(shellLayoutAtom, () => requestAnimationFrame(onChange));
  return () => {
    observer.disconnect();
    stopLayout();
    if (gesture === moving) gesture = () => false;
    if (waiting) cancelAnimationFrame(waiting);
  };
}
