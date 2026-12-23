// What the inspector shows and how it was asked to show it. The canvas
// publishes its selection and the level of the workflow it shows (the root, or
// the inside of a subgraph) here; the inspector, its commands and the setting
// that opens it on a selection read them. The inspector holds the right side
// of the canvas like Runs, the assistant and the comments: one of them at a
// time, through the layout actions.

import { useEffect } from 'react';
import { atom, getDefaultStore } from 'jotai';
import { requestNodeSelection } from '../canvasInput/createNode';
import { closeRightDock, openRightDock, rightDockOpener } from '../layout/layoutActions';
import { shellLayoutAtom } from '../layout/shellLayout';
import { getSetting } from '../../settings/store';
import type { WorkflowEdge, WorkflowNode } from '../../types';

export type InspectorTab = 'parameters' | 'info' | 'run';
export const INSPECTOR_TABS: readonly InspectorTab[] = ['parameters', 'info', 'run'];

/** The tab the inspector shows; it stays when another node is selected. */
export const inspectorTabAtom = atom<InspectorTab>('parameters');

/** The nodes selected on the canvas, by their ids at the level on screen. Written at most once per frame. */
export const selectedNodeIdsAtom = atom<readonly string[]>([]);

/** The nodes and links of the level the canvas shows, in the canvas's ids. */
export interface CanvasLevel {
  nodes: WorkflowNode[];
  edges: WorkflowEdge[];
}

/** Null while no canvas is on screen. */
export const canvasLevelAtom = atom<CanvasLevel | null>(null);

/**
 * Raised by every command that opens the inspector: the panel puts the caret
 * in its search box, once it shows `nodeId` when one was asked for.
 */
export const inspectorFocusRequestAtom = atom<{ seq: number; nodeId?: string }>({ seq: 0 });

export type ParamSection = 'required' | 'optional' | 'advanced';

/** Which sections of the Parameters tab are open; the same for every node, for this session. */
export const inspectorSectionsAtom = atom<Record<ParamSection, boolean>>({ required: true, optional: true, advanced: false });

/** The inspector is on screen (not waiting out of sight for want of room). */
export const inspectorShownAtom = atom(get => {
  const dock = get(shellLayoutAtom).rightDock;
  return dock?.id === 'inspector' && !dock.collapsed;
});

const store = getDefaultStore();

export function inspectorShown(): boolean {
  return store.get(inspectorShownAtom);
}

/**
 * Shows the inspector, on `tab` when given, for `nodeId` when given (the node
 * becomes the selection), with the caret in its search box.
 */
export function openInspector(tab?: InspectorTab, nodeId?: string): void {
  if (tab) store.set(inspectorTabAtom, tab);
  if (nodeId) {
    const selected = store.get(selectedNodeIdsAtom);
    if (selected.length !== 1 || selected[0] !== nodeId) requestNodeSelection([nodeId]);
  }
  openRightDock('inspector');
  store.set(inspectorFocusRequestAtom, request => ({ seq: request.seq + 1, nodeId }));
}

/**
 * What F4 does: closes the inspector, or shows it (also when it waits out of
 * sight). A focus that would go with it goes where Escape puts it: to the
 * selected node, else to what the inspector was opened from.
 */
export function toggleInspector(): void {
  if (!inspectorShown()) {
    openInspector();
    return;
  }
  const holdsFocus = document.activeElement?.closest('[data-dock="inspector"]');
  closeRightDock('inspector');
  if (!holdsFocus) return;
  (document.querySelector<HTMLElement>('.react-flow__node.selected') ?? rightDockOpener('inspector'))?.focus({ preventScroll: true });
}

/**
 * With the setting on, a selection shows the inspector when the right side
 * holds nothing: it never takes the place of Runs, the assistant, the
 * comments or a panel docked there, and never puts the panel open on the
 * left out of sight (a window too narrow for both: F4 still opens it).
 */
function revealOnSelection(ids: readonly string[]): void {
  if (ids.length === 0 || !getSetting('bionodulo.inspector.openOnSelection')) return;
  const layout = store.get(shellLayoutAtom);
  if (layout.rightDock !== null || layout.panels.some(panel => panel.placement === 'right')) return;
  if (layout.inspectorHidesLeft) return;
  openRightDock('inspector');
}

let pendingSelection: readonly string[] | null = null;
let selectionFrame: number | null = null;

function sameIds(a: readonly string[], b: readonly string[]): boolean {
  return a.length === b.length && a.every((id, index) => id === b[index]);
}

function flushSelection(): void {
  selectionFrame = null;
  const ids = pendingSelection;
  pendingSelection = null;
  if (!ids || sameIds(store.get(selectedNodeIdsAtom), ids)) return;
  store.set(selectedNodeIdsAtom, ids);
  revealOnSelection(ids);
}

/**
 * The canvas's selection changed. A box drawn over the canvas changes it on
 * every frame it grows; the inspector follows once per frame.
 */
export function publishSelection(ids: readonly string[]): void {
  pendingSelection = ids;
  if (selectionFrame === null) selectionFrame = requestAnimationFrame(flushSelection);
}

/** The canvas hands the level it shows to the inspector while it is mounted. */
export function usePublishCanvasLevel(nodes: WorkflowNode[], edges: WorkflowEdge[]): void {
  useEffect(() => {
    store.set(canvasLevelAtom, { nodes, edges });
  }, [nodes, edges]);
  useEffect(() => () => {
    store.set(canvasLevelAtom, null);
    publishSelection([]);
  }, []);
}
