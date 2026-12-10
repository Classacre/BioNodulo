// The view when the canvas changes size or a panel comes to lie over it: a
// panel docking beside it or lying over it (a narrow window), the console, the
// window itself. Where the camera goes is cameraAfterResize's rule; this hook
// notices the change, knows what the person works on and holds the move while
// a gesture is under way. A node being dragged, a link being drawn, a
// selection box, a field being typed in or a Quick Add a released link just
// opened would otherwise have the canvas move under the pointer or the caret:
// the move waits until the gesture ends, and then a frame longer, so React
// Flow has settled the drop target of a link before the view moves.
import { useEffect, useRef, type RefObject } from 'react';
import { useReactFlow, useStoreApi } from '@xyflow/react';
import { getDefaultStore } from 'jotai';
import { quickAddAtom } from '../../../features/canvasInput/quickAdd';
import { shellLayoutAtom } from '../../../features/layout/shellLayout';
import { cameraAfterResize, type Box, type CanvasFrame } from '../../../utils/cameraPolicy';
import { boxOnCanvas, freeArea, inFreeArea, measureCanvasCover } from '../../../utils/canvasFreeArea';

interface Snapshot {
  frame: CanvasFrame;
  window: { width: number; height: number };
}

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

const FIELD = 'input, textarea, select, [contenteditable="true"]';

/** The field of a node (a parameter, a title) that has the keyboard on this canvas, if one does. */
export function editedField(host: HTMLElement | null): HTMLElement | null {
  const active = document.activeElement;
  if (!host || !(active instanceof HTMLElement) || !host.contains(active) || !active.matches(FIELD)) return null;
  return active.closest('.react-flow__node') ? active : null;
}

/** The node whose field has the keyboard on this canvas, if one does. */
export function editedNodeId(host: HTMLElement | null): string | null {
  return editedField(host)?.closest<HTMLElement>('.react-flow__node')?.dataset.id ?? null;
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

export function useCanvasResize({ hostRef, locked, framePending, measuredBoxes, selectedIds }: ResizeInput): void {
  const rf = useReactFlow();
  const store = useStoreApi();
  const lockedRef = useRef(locked); lockedRef.current = locked;
  const inputs = useRef({ framePending, measuredBoxes }); inputs.current = { framePending, measuredBoxes };

  useEffect(() => {
    const host = hostRef.current;
    if (!host || typeof ResizeObserver === 'undefined') return;
    const jotai = getDefaultStore();

    const snapshot = (): Snapshot => {
      const rect = host.getBoundingClientRect();
      return {
        frame: { origin: { x: rect.left, y: rect.top }, cover: measureCanvasCover(host) },
        window: { width: window.innerWidth, height: window.innerHeight },
      };
    };
    const laidOut = (shot: Snapshot) => host.clientWidth > 0 && host.clientHeight > 0 && shot.frame.cover.width > 0;
    // The island grows with a message: that is not a change of the canvas.
    const changed = (a: Snapshot, b: Snapshot) => a.frame.origin.x !== b.frame.origin.x || a.frame.origin.y !== b.frame.origin.y
      || a.frame.cover.width !== b.frame.cover.width || a.frame.cover.height !== b.frame.cover.height
      || a.frame.cover.edges.left !== b.frame.cover.edges.left || a.frame.cover.edges.right !== b.frame.cover.edges.right;

    // What the person works on: the node being edited, else the selection.
    const focus = (): Box | null => {
      const edited = editedNodeId(host);
      return union(inputs.current.measuredBoxes(edited ? [edited] : Array.from(selectedIds.current ?? [])));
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
        shown: inputs.current.measuredBoxes(shownIds),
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
        const { before, shown } = held;
        held = null;
        last = snapshot();
        if (!inputs.current.framePending() && !lockedRef.current) apply(before, last, shown);
      });
    };

    const onChange = () => {
      const next = snapshot();
      if (!changed(last, next)) return;
      const wasLaidOut = laidOut(last);
      const before = held?.before ?? last;
      const shown = held?.shown ?? (wasLaidOut ? shownIn(last) : []);
      last = next;
      if (!wasLaidOut || !laidOut(next) || inputs.current.framePending() || lockedRef.current) {
        held = null;
        return;
      }
      if (busy()) {
        held = { before, shown };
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
  }, [rf, store, hostRef, selectedIds]);
}
