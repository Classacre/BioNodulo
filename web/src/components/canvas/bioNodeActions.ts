import { createContext } from 'react';
import type { ParamsExpanded } from '../../utils/paramVisibility';

// What a node draws that edits the workflow: its resize handles, its
// parameter fields and its title. Passed via context — NOT via each node's
// `data` — so node data stays value-stable and the memoized <BioNode> does not
// re-render every frame of a drag just because a fresh callback identity
// landed in its props. Everything else a node offers is a command, run from
// the selection toolbar and the context menu.
export interface BioNodeActions {
  /** Commit a native <NodeResizer> resize back to the workflow node's ui. */
  resize: (id: string, width: number, height: number) => void;
  /** Update a node param from an on-node widget. `history` (default true) pushes
   *  an undo entry — pass false for continuous input (slider drag) and true on
   *  release. */
  setParam: (id: string, key: string, value: unknown, history?: boolean) => void;
  /** Rename a node or a group frame; '' brings back its default title. */
  setTitle: (id: string, title: string) => void;
  /** Open a node's hidden parameters ("N more", "Advanced") or close them. Not an undo step. */
  setParamsExpanded: (id: string, expanded: ParamsExpanded | undefined) => void;
}

export const BioNodeActionsContext = createContext<BioNodeActions | null>(null);
