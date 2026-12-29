// The tab on screen as the shell last drew it, for the parts of the editor the
// shell's render does not draw: the modals, the queue mode, the top bar's
// collaboration button. The tabs themselves live in useWorkflow and the node
// catalogue in useObjectInfo; the shell publishes these after each render in
// which they changed (usePublishOpenTab), so a reader renders once, with what
// was drawn.
import { useLayoutEffect } from 'react';
import { atom, getDefaultStore } from 'jotai';
import type { ObjectInfo, Workflow } from '../types';

/** The open tab's workflow; null until the shell has drawn it once. */
export const openWorkflowAtom = atom<Workflow | null>(null);

/** The open tab's workflow id: changes when another tab is shown, not on an edit. */
export const openWorkflowIdAtom = atom(get => get(openWorkflowAtom)?.id ?? null);

/** Each open tab's name by workflow id: changes when a tab opens, closes or is renamed. */
export const openWorkflowNamesAtom = atom<Readonly<Record<string, string>>>({});

/** The node catalogue (the backend's object_info) the editor works with. */
export const nodeCatalogAtom = atom<ObjectInfo>({});

export interface OpenTab {
  workflow: Workflow;
  workflowNames: Readonly<Record<string, string>>;
  catalog: ObjectInfo;
}

/** Publishes what the shell drew; each atom is written only when its value is another one. */
export function usePublishOpenTab({ workflow, workflowNames, catalog }: OpenTab): void {
  const store = getDefaultStore();
  useLayoutEffect(() => { store.set(openWorkflowAtom, workflow); }, [store, workflow]);
  useLayoutEffect(() => { store.set(openWorkflowNamesAtom, workflowNames); }, [store, workflowNames]);
  useLayoutEffect(() => { store.set(nodeCatalogAtom, catalog); }, [store, catalog]);
}
