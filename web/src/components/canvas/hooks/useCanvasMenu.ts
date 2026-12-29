// Which context menu is open and on what: a node, a group frame, a link or the
// empty canvas, with the pointer in flow coordinates for the items that place
// something there. canvasMenus.buildMenuItems turns it into items. A
// right-click on a node outside the selection selects it alone, links
// included, as a click does, so the menu's commands act on what the menu was
// opened on; inside the selection they act on all of it.
import { useCallback, useState, type Dispatch, type SetStateAction } from 'react';
import { useReactFlow, type Edge as RFEdge, type Node as RFNode } from '@xyflow/react';
import type { FlowPoint } from '../canvasModel';
import type { MenuTarget } from '../canvasMenus';

export interface OpenMenu {
  /** Where it opens on screen. */
  x: number;
  y: number;
  target: MenuTarget;
}

export function useCanvasMenu(setRfNodes: Dispatch<SetStateAction<RFNode[]>>, setRfEdges: Dispatch<SetStateAction<RFEdge[]>>) {
  const rf = useReactFlow();
  const [menu, setMenu] = useState<OpenMenu | null>(null);
  const open = useCallback((e: React.MouseEvent | MouseEvent, target: (at: FlowPoint) => MenuTarget) => {
    e.preventDefault();
    setMenu({ x: e.clientX, y: e.clientY, target: target(rf.screenToFlowPosition({ x: e.clientX, y: e.clientY })) });
  }, [rf]);
  const onNodeContextMenu = useCallback((e: React.MouseEvent, node: RFNode) => {
    if (!node.selected) {
      setRfNodes(ns => ns.map(n => ((n.selected ?? false) === (n.id === node.id) ? n : { ...n, selected: n.id === node.id })));
      setRfEdges(es => (es.some(edge => edge.selected) ? es.map(edge => (edge.selected ? { ...edge, selected: false } : edge)) : es));
    }
    open(e, at => ({ kind: node.type === 'group' ? 'group' : 'node', nodeId: node.id, at }));
  }, [open, setRfNodes, setRfEdges]);
  const onEdgeContextMenu = useCallback((e: React.MouseEvent, edge: RFEdge) => {
    open(e, at => ({ kind: 'edge', edgeId: edge.id, at }));
  }, [open]);
  const onPaneContextMenu = useCallback((e: React.MouseEvent | MouseEvent) => {
    open(e, at => ({ kind: 'pane', at }));
  }, [open]);
  /** The menu of a node or group frame, opened at a point on screen (the toolbar's More). */
  const openFor = useCallback((nodeId: string, screen: { x: number; y: number }) => {
    const node = rf.getNode(nodeId);
    if (!node) return;
    setMenu({
      x: screen.x, y: screen.y,
      target: { kind: node.type === 'group' ? 'group' : 'node', nodeId, at: rf.screenToFlowPosition(screen) },
    });
  }, [rf]);
  const close = useCallback(() => setMenu(null), []);
  return { menu, onNodeContextMenu, onEdgeContextMenu, onPaneContextMenu, openFor, close };
}
