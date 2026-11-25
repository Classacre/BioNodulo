// The node selection, and what collaborators see of this user: the selection
// and the pointer, published to the collaboration awareness.
import { useCallback, useEffect, useRef, useState } from 'react';
import { useReactFlow, type OnSelectionChangeParams } from '@xyflow/react';
import { useSetAtom } from 'jotai';
import type { AwarenessState } from '../../../collab/types';
import { editableTarget } from '../../../commands/keybindingService';
import { publishSelection } from '../../../features/inspector/inspectorState';
import { selectedNodeIdAtom } from '../../../state/uiAtoms';

/**
 * A press on the canvas (not in one of its fields) ends a text selection left
 * elsewhere on the page, a line of the log say, as Firefox does by itself:
 * Ctrl+C leaves a text selection to the browser, so a stale one would be
 * copied instead of the nodes. Text just selected is still copied while the
 * user stays where they selected it.
 */
export function endOutsideTextSelection(event: React.PointerEvent<HTMLElement>): void {
  const host = event.currentTarget;
  // React passes on presses inside a menu or dialog drawn into a portal.
  if (!(event.target instanceof Node) || !host.contains(event.target) || editableTarget(event.target)) return;
  const selection = window.getSelection();
  if (!selection || selection.isCollapsed || !selection.anchorNode || host.contains(selection.anchorNode)) return;
  selection.removeAllRanges();
}

export function useCanvasSelection(onCollabSelection?: (selection: AwarenessState['selection']) => void) {
  const setSelectedNodeId = useSetAtom(selectedNodeIdAtom);
  // Reactive selection (for the multi-select toolbar); the ref mirror is for
  // callbacks that need the latest value without re-binding.
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const selectedIdsRef = useRef<Set<string>>(new Set());
  const selectedLinkIdsRef = useRef<Set<string>>(new Set());
  const onCollabSelectionRef = useRef(onCollabSelection);
  onCollabSelectionRef.current = onCollabSelection;
  const onSelectionChange = useCallback((params: OnSelectionChangeParams) => {
    const idList = params.nodes.map(n => n.id);
    const ids = new Set(idList);
    selectedIdsRef.current = ids;
    selectedLinkIdsRef.current = new Set(params.edges.map(edge => edge.id));
    setSelectedIds(idList);
    setSelectedNodeId(ids.size === 1 ? idList[0] : null);
    publishSelection(idList);
    onCollabSelectionRef.current?.({ nodeIds: idList, box: null });
  }, [setSelectedNodeId]);
  return { selectedIds, selectedIdsRef, selectedLinkIdsRef, onSelectionChange };
}

// The pointer is published in flow (world) coordinates, throttled to one update
// per animation frame so pointer moves do not flood the network.
export function useCursorBroadcast(onCollabCursor?: (cursor: AwarenessState['cursor']) => void) {
  const rf = useReactFlow();
  const onCollabCursorRef = useRef(onCollabCursor);
  onCollabCursorRef.current = onCollabCursor;
  const cursorRafRef = useRef<number | null>(null);
  const pendingCursorRef = useRef<{ x: number; y: number } | null>(null);
  const onMouseMove = useCallback((e: React.MouseEvent) => {
    if (!onCollabCursorRef.current) return;
    pendingCursorRef.current = { x: e.clientX, y: e.clientY };
    if (cursorRafRef.current != null) return;
    cursorRafRef.current = requestAnimationFrame(() => {
      cursorRafRef.current = null;
      const p = pendingCursorRef.current;
      if (!p) return;
      const world = rf.screenToFlowPosition({ x: p.x, y: p.y });
      onCollabCursorRef.current?.({ x: p.x, y: p.y, visible: true, worldX: world.x, worldY: world.y });
    });
  }, [rf]);
  const onMouseLeave = useCallback(() => {
    if (cursorRafRef.current != null) { cancelAnimationFrame(cursorRafRef.current); cursorRafRef.current = null; }
    onCollabCursorRef.current?.({ x: 0, y: 0, visible: false });
  }, []);
  useEffect(() => () => {
    if (cursorRafRef.current != null) cancelAnimationFrame(cursorRafRef.current);
  }, []);
  return { onMouseMove, onMouseLeave };
}
