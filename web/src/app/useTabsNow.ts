// The open tabs as they are now, for work that outlives a render: a load that
// resolves, a room that hands content over, a close that asks first.
import { useCallback, useEffect, useRef } from 'react';
import type { OpenWorkflow } from '../features/workflow/openWorkflow';

export interface TabsNow {
  /** The tabs as last rendered. */
  workflowsRef: { readonly current: OpenWorkflow[] };
  /** The tabs that hold work not stored yet, as last committed. */
  dirtyIdsRef: { readonly current: ReadonlySet<string> };
  /** The tabs, the place of the one on screen and the unsaved ones, together. */
  getTabs: () => { workflows: OpenWorkflow[]; activeIndex: number; unsaved: ReadonlySet<string> };
}

export function useTabsNow(workflows: OpenWorkflow[], activeIndex: number, dirtyIds: ReadonlySet<string>): TabsNow {
  const workflowsRef = useRef(workflows);
  workflowsRef.current = workflows;
  const activeIndexRef = useRef(activeIndex);
  activeIndexRef.current = activeIndex;
  const dirtyIdsRef = useRef(dirtyIds);
  useEffect(() => { dirtyIdsRef.current = dirtyIds; }, [dirtyIds]);
  const getTabs = useCallback(() => ({
    workflows: workflowsRef.current, activeIndex: activeIndexRef.current, unsaved: dirtyIdsRef.current,
  }), []);
  return { workflowsRef, dirtyIdsRef, getTabs };
}
