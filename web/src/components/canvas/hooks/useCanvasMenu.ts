// Which context menu is open and on what: a node, a group frame, a link or the
// empty canvas, with the pointer in flow coordinates for the items that place
// something there. canvasMenus.buildMenuItems turns it into items.
import { useCallback, useState } from 'react';
import { useReactFlow, type Edge as RFEdge, type Node as RFNode } from '@xyflow/react';
import type { FlowPoint } from '../canvasModel';
import type { MenuTarget } from '../canvasMenus';

export interface OpenMenu {
  /** Where it opens on screen. */
  x: number;
  y: number;
  target: MenuTarget;
}

export function useCanvasMenu() {
  const rf = useReactFlow();
  const [menu, setMenu] = useState<OpenMenu | null>(null);
  const open = useCallback((e: React.MouseEvent | MouseEvent, target: (at: FlowPoint) => MenuTarget) => {
    e.preventDefault();
    setMenu({ x: e.clientX, y: e.clientY, target: target(rf.screenToFlowPosition({ x: e.clientX, y: e.clientY })) });
  }, [rf]);
  const onNodeContextMenu = useCallback((e: React.MouseEvent, node: RFNode) => {
    open(e, at => ({ kind: node.type === 'group' ? 'group' : 'node', nodeId: node.id, at }));
  }, [open]);
  const onEdgeContextMenu = useCallback((e: React.MouseEvent, edge: RFEdge) => {
    open(e, at => ({ kind: 'edge', edgeId: edge.id, at }));
  }, [open]);
  const onPaneContextMenu = useCallback((e: React.MouseEvent | MouseEvent) => {
    open(e, at => ({ kind: 'pane', at }));
  }, [open]);
  const close = useCallback(() => setMenu(null), []);
  return { menu, onNodeContextMenu, onEdgeContextMenu, onPaneContextMenu, close };
}
