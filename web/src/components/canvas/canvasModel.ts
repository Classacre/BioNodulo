// Types shared by the canvas and the code that drives it: what a workflow
// node looks like once resolved for drawing (GraphNode), and the imperative
// handle the editor uses to act on the canvas (WorkflowCanvasRef).
import type { NodeMetadata, NodeStatus } from '../../types';
import type { FitViewOptions } from '@xyflow/react';

export interface GraphNode {
  id: string;
  type: string;
  category: string;
  width: number;
  height: number;
  inputs: { name: string; type: string; connected: boolean }[];
  outputs: { name: string; type: string; connected: boolean }[];
  // Connected engine-only ports anchor to the fixed header without new rows.
  headerInputs?: { name: string; type: string; connected: boolean }[];
  headerOutputs?: { name: string; type: string; connected: boolean }[];
  params: Record<string, unknown>;
  // Param keys promoted from widgets to input ports (see WorkflowNode.ui).
  promotedInputs: string[];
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
   *  card look + a SUBGRAPH chip in the header (see BioNode / index.css). */
  isSubgraph: boolean;
}

export interface WorkflowCanvasRef {
  fitView: (options?: FitViewOptions) => void;
  /**
   * Frame a workflow that is being opened into a tab, once the canvas shows
   * its nodes measured; a saved camera of that tab does not apply.
   */
  frameWorkflow: (workflowId: string) => void;
  focusNode: (nodeId: string) => void;
  setViewport: (viewport: { x: number; y: number; scale: number }) => void;
  getViewport: () => { x: number; y: number; scale: number };
  getSelectedNodeIds: () => string[];
  executeSelected: () => void;
  /** Project a screen (client) coordinate to flow/world coordinates — native
   *  React Flow projection, used e.g. by file-drop to place a node under the
   *  cursor. */
  screenToFlowPosition: (clientX: number, clientY: number) => { x: number; y: number };
  /** Wrap the current selection in a native group node. */
  createGroupFromSelection: () => void;
  /** Dissolve every selected group, keeping its children. */
  ungroupSelection: () => void;
  /** Step out of the subgraph being viewed, one level. */
  exitSubgraph: () => void;
  /** Topological auto-layout: lays out all nodes in horizontal columns based
   *  on dependency depth. */
  autoLayout: () => void;
}
