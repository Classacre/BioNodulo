// Where things added to the canvas go. The canvas registers the placement
// reader that every add path asks (what is in view, what is taken, the snap
// grid), opens Quick Add on a double-click of empty canvas and closes it when
// the level changes or the camera moves, and remembers where the pointer last
// was over the canvas, for a paste.
import { useCallback, useEffect, useRef, type RefObject } from 'react';
import { useReactFlow } from '@xyflow/react';
import { setCanvasPlacementReader, newNodePosition } from '../../../state/canvasViewport';
import { createCanvasPlacementReader } from '../../../features/canvasInput/placement';
import { closeQuickAdd, isEmptyCanvasTarget, openQuickAdd } from '../../../features/canvasInput/quickAdd';
import type { ObjectInfo } from '../../../types';
import type { FlowPoint } from '../canvasModel';
import type { SubgraphView } from './useSubgraphView';

interface PlacementInput {
  hostRef: RefObject<HTMLDivElement | null>;
  view: SubgraphView;
  workflowId?: string;
  objectInfo: ObjectInfo;
  /** The snap grid in flow units while snapping is on, else null. */
  snapGrid: number | null;
  screenToFlow: (point: { x: number; y: number }) => FlowPoint;
  dropFrameOnUserMove: (event: MouseEvent | TouchEvent | null) => void;
}

export function useCanvasPlacement({ hostRef, view, workflowId, objectInfo, snapGrid, screenToFlow, dropFrameOnUserMove }: PlacementInput) {
  const rf = useReactFlow();
  const objectInfoRef = useRef(objectInfo); objectInfoRef.current = objectInfo;
  const snapGridRef = useRef(snapGrid); snapGridRef.current = snapGrid;
  useEffect(() => {
    setCanvasPlacementReader(createCanvasPlacementReader({
      host: () => hostRef.current,
      screenToFlow: point => rf.screenToFlowPosition(point),
      nodes: () => view.refs.nodes.current,
      objectInfo: () => objectInfoRef.current,
      measured: id => {
        const size = rf.getNode(id)?.measured;
        return size?.width && size.height ? { width: size.width, height: size.height } : undefined;
      },
      snapGrid: () => snapGridRef.current,
    }));
    return () => setCanvasPlacementReader(null);
  }, [rf, view.refs, hostRef]);

  // Quick Add belongs to the level it was opened on: it closes when the tab or
  // the level changes, and when the user starts to pan or zoom.
  const levelKey = `${workflowId ?? ''}::${view.path.join('.')}`;
  useEffect(() => () => closeQuickAdd(), [levelKey]);
  const onMoveStart = useCallback((event: MouseEvent | TouchEvent | null) => {
    dropFrameOnUserMove(event);
    closeQuickAdd();
  }, [dropFrameOnUserMove]);
  // A double-click on empty canvas (or inside a group frame) opens Quick Add
  // there; React Flow's zoom on double-click is off, as one gesture cannot mean both.
  const onHostDoubleClick = useCallback((event: React.MouseEvent) => {
    if (!isEmptyCanvasTarget(event.target)) return;
    const screen = { x: event.clientX, y: event.clientY };
    openQuickAdd({ screen, flow: screenToFlow(screen) });
  }, [screenToFlow]);

  // The pointer in window coordinates while it is over the canvas, turned into
  // flow coordinates only when asked, so a pan in between is taken into account.
  const pointerRef = useRef<{ x: number; y: number } | null>(null);
  const trackPointer = useCallback((event: React.MouseEvent) => {
    pointerRef.current = { x: event.clientX, y: event.clientY };
  }, []);
  const forgetPointer = useCallback(() => { pointerRef.current = null; }, []);
  /**
   * Where a paste goes: its top-left corner at the pointer over the canvas,
   * else its middle (`centred`) in the middle of what is in view.
   */
  const pastePoint = useCallback((): { point: FlowPoint; centred: boolean } => {
    const pointer = pointerRef.current;
    if (pointer) return { point: screenToFlow(pointer), centred: false };
    const [x, y] = newNodePosition();
    return { point: { x, y }, centred: true };
  }, [screenToFlow]);

  return { onMoveStart, onHostDoubleClick, trackPointer, forgetPointer, pastePoint };
}
