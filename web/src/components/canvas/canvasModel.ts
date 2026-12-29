// Types shared by the canvas and the code that drives it: what a workflow
// node looks like once resolved for drawing (GraphNode), and the imperative
// handle the editor uses to act on the canvas (WorkflowCanvasRef).
import type { NodeMetadata, NodeStatus, WorkflowNode } from '../../types';
import type { ParamDensity, ParamLayers, ParamsExpanded } from '../../utils/paramVisibility';
import type { FitViewOptions } from '@xyflow/react';
import type { AlignEdge, DistributeAxis } from './alignment';
import type { BioNodeActions } from './bioNodeActions';
import type { ClipboardPayload } from './clipboard';
import type { NodeFlag } from './model/nodeFlags';

/** How the canvas tells whoever keeps the undo history where one step ends. */
export interface CanvasHistoryCallbacks {
  /** The changes handed up since the last step are one step. */
  onPushHistory: () => void;
  /**
   * Brackets changes that must be exactly one step: an edit still waiting for
   * its own step gets it at the begin, and nothing in between is cut up. A
   * history without groups gets a push before and a push after instead.
   */
  onBeginHistory?: () => void;
  /** False when the document was no longer the one on screen, so the changes were not taken. */
  onEndHistory?: () => boolean | void;
}

export interface GraphNode {
  id: string;
  type: string;
  category: string;
  width: number;
  height: number;
  /**
   * `label`: what a subgraph node's port is called (the inner port it leads to); others are named from the catalogue.
   * `gathers`: the input keeps several links (utils/inputLinks.ts).
   */
  inputs: { name: string; type: string; connected: boolean; label?: string; gathers?: boolean }[];
  outputs: { name: string; type: string; connected: boolean; label?: string }[];
  // Connected engine-only ports anchor to the fixed header without new rows.
  headerInputs?: { name: string; type: string; connected: boolean }[];
  headerOutputs?: { name: string; type: string; connected: boolean }[];
  params: Record<string, unknown>;
  /** Parameter keys fed by a link: their row shows "linked" instead of a field. */
  linkedParams: string[];
  /** The parameter fields in the layers the body draws them in; absent on a node without any. */
  paramLayers?: ParamLayers;
  /** How far the hidden parameters are opened (ui.paramsExpanded). */
  paramsExpanded?: ParamsExpanded;
  /** The "Parameters on nodes" setting the layers were made for. */
  paramDensity?: ParamDensity;
  meta: NodeMetadata | null;
  color: string;
  muted: boolean;
  bypassed: boolean;
  collapsed: boolean;
  pinned: boolean;
  shape: 'round' | 'box' | 'card';
  title: string;
  status?: NodeStatus['status'];
  visualOnly: boolean;
  /** Engine subgraph node (wn.type === 'subgraph'): gets a distinct stacked
   *  card look + a SUBGRAPH chip in the header (see BioNode / styles/canvas.css). */
  isSubgraph: boolean;
}

/** A point in flow (world) coordinates. */
export interface FlowPoint {
  x: number;
  y: number;
}

/**
 * Everything the canvas can do to the workflow on screen. Nodes get the node
 * actions through BioNodeActionsContext; the commands reach all of them
 * through `WorkflowCanvasRef.actions`, with the nodes they act on (the
 * selection, or the node a menu was opened on) or the target of a menu.
 */
export interface CanvasActions extends BioNodeActions {
  /** Keep a parameter on the node whatever its value (ui.shownParams), or stop keeping it there. One undo step. */
  setShownParam: (id: string, key: string, shown: boolean) => void;
  /** Open the node's comment thread (also to start one). */
  openComments: (nodeId: string) => void;
  /** Open the node's log beside it. */
  openLogs: (nodeId: string) => void;
  enterSubgraph: (nodeId: string) => void;
  /** Dissolve a subgraph node back into its inner nodes. */
  unpackSubgraph: (nodeId: string) => void;
  /** Wrap the selected nodes in one subgraph node. */
  convertSelectionToSubgraph: () => void;
  /** Remove a link; a subgraph boundary link removes its port. */
  removeEdge: (edgeId: string) => void;
  /**
   * Give the links into one input this order, which is the order of their
   * values in a run. One undo step; nothing when they stand so already. The
   * links of a subgraph's Inputs panel come before them and are left out.
   */
  orderLinks: (edgeIds: readonly string[]) => void;
  /** Split a link with a reroute node at `at`. */
  insertReroute: (edgeId: string, at: FlowPoint) => void;
  addReroute: (at: FlowPoint) => void;
  selectAll: () => void;
  /** Download a PNG of the canvas as it is drawn. */
  exportThumbnail: () => void;
  /** Switch a flag on for all of `ids`, or off when every one has it already. */
  toggleFlag: (ids: readonly string[], flag: NodeFlag) => void;
  /** Collapse all of `ids`, or expand them when every one is collapsed. */
  toggleCollapse: (ids: readonly string[]) => void;
  /** Make each of `ids` as wide as a new node of its kind is made, to read its labels whole. One undo step. */
  fitWidth: (ids: readonly string[]) => void;
  setColor: (ids: readonly string[], color: string) => void;
  /**
   * Delete nodes: pinned ones stay, a frame selected alone keeps its nodes.
   * With `withSelectedLinks`, the selected links go as well.
   */
  remove: (ids: readonly string[], options?: { withSelectedLinks?: boolean }) => void;
  /** Turn the title of a node or group frame into a field. */
  rename: (id: string) => void;
  /** The payload of `ids` (a frame brings its nodes), or null when none can be copied. */
  copy: (ids: readonly string[]) => ClipboardPayload | null;
  /**
   * Delete `ids`, a frame with the nodes in it, and return the payload of
   * exactly what goes (pinned nodes stay), or null when nothing does.
   */
  cut: (ids: readonly string[]) => ClipboardPayload | null;
  /**
   * Add a payload's nodes, selected, as one undo step: at `at` (flow
   * coordinates) or else at the pointer, moved off other nodes. With
   * `withIncoming`, the links into it from nodes that are still here come back.
   */
  paste: (payload: ClipboardPayload, options?: { at?: FlowPoint; withIncoming?: boolean }) => WorkflowNode[];
  /** Copies of `ids` and the links between them, beside them, selected. */
  duplicate: (ids: readonly string[]) => void;
  align: (ids: readonly string[], edge: AlignEdge) => void;
  distribute: (ids: readonly string[], axis: DistributeAxis) => void;
  /** Dissolve a group frame, keeping its nodes. */
  ungroup: (groupId: string) => void;
  /** Delete a group frame and keep its nodes. */
  deleteFrame: (groupId: string) => void;
  /** Delete a group frame and every node in it. */
  deleteGroup: (groupId: string) => void;
  /** Make each of these group frames as large as the nodes in it need; empty and pinned frames stay. One undo step. */
  fitFrames: (frameIds: readonly string[]) => void;
  /** Select the nodes in a group frame. */
  selectGroupContents: (groupId: string) => void;
}

/**
 * The canvas's imperative handle. The editor reaches the canvas only through
 * it: commands get it as `CommandContext.canvas`, the shell through a ref.
 */
export interface WorkflowCanvasRef {
  fitView: (options?: FitViewOptions) => void;
  /**
   * Frame a workflow that is being opened into a tab, once the canvas shows
   * its nodes measured: every node, in the part of the canvas nothing lies
   * over. A saved camera of that tab does not apply. Ask before the canvas
   * shows the new nodes; a caller that may come later names the nodes they
   * `replaced`.
   */
  frameWorkflow: (workflowId: string, replaced?: WorkflowNode[]) => void;
  /** Select a node and frame it, keeping clear of the panels over the canvas. */
  focusNode: (nodeId: string) => void;
  /** Move the camera; nothing happens while the view is locked. */
  setViewport: (viewport: { x: number; y: number; scale: number }) => void;
  getViewport: () => { x: number; y: number; scale: number };
  getSelectedNodeIds: () => string[];
  /** The links selected on the canvas (Delete removes them with the nodes). */
  getSelectedLinkIds: () => string[];
  /** The frames among the selected nodes (what Ungroup dissolves). */
  getSelectedFrameIds: () => string[];
  executeSelected: () => void;
  /**
   * Project a screen (client) point to flow coordinates, with React Flow's
   * own projection: where a node dropped or created at the pointer goes.
   */
  screenToFlow: (point: { x: number; y: number }) => FlowPoint;
  /** The free part of the canvas (clear of the panels over it and the island) in flow coordinates, or null before it has a size. */
  getViewportRect: () => { x: number; y: number; width: number; height: number } | null;
  /** Wrap the current selection in a native group node. */
  createGroupFromSelection: () => void;
  /** Dissolve every selected group, keeping its children. */
  ungroupSelection: () => void;
  /** Step out of the subgraph being viewed, one level. */
  exitSubgraph: () => void;
  /** Arrange the top-level nodes into a packed block, then fit. */
  autoLayout: () => void;
  /** Zoom to 100 % around the middle of the canvas. */
  zoomToActualSize: () => void;
  actions: CanvasActions;
}
