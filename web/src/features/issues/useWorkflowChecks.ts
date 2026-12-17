// What would stop a run of the open tab, kept up to date: two seconds after
// what a run is made of changed, the workflow is validated and what it needs
// installed is resolved; another tab drops the previous tab's report; the
// Issues panel, the marks on the canvas and the run gate read the result.
import { useEffect, useMemo, useRef } from 'react';
import type { ObjectInfo, ResolveReport, Workflow } from '../../types';
import { isDrawingOnly } from '../../utils/drawingOnly';
import { runContentKey } from '../runs/foreignContent';
import { useIssueSources } from './issuesStore';

/** How long the open workflow rests before it is checked again. */
export const CHECK_DELAY_MS = 2000;

export interface WorkflowChecksInput {
  workflow: Workflow;
  /** The open tab's place in the strip: another tab is another workflow to check. */
  activeIndex: number;
  objectInfo: ObjectInfo;
  validate: (workflow: Workflow) => unknown;
  resolve: (workflow: Workflow) => Promise<unknown>;
  resolveReport: ResolveReport | null;
  clearResolveReport: () => void;
  /** Someone else's host checks nothing for its guest: it runs nothing of theirs. */
  hostGuest: boolean;
  /** This computer runs the workflow, and the host's own checks (tools, environment) apply. */
  localHost: boolean;
  hostChecks: boolean;
}

export function useWorkflowChecks({
  workflow, activeIndex, objectInfo, validate, resolve, resolveReport, clearResolveReport, hostGuest, localHost, hostChecks,
}: WorkflowChecksInput): void {
  const latest = useRef(workflow);
  useEffect(() => { latest.current = workflow; }, [workflow]);
  // What a run of the open workflow is made of: a note's text, a frame's
  // title and the places of nodes are not part of it.
  const contentKey = useMemo(
    () => runContentKey({ id: workflow.id, nodes: workflow.nodes, edges: workflow.edges }),
    [workflow.id, workflow.nodes, workflow.edges],
  );

  // Notes, frames and reroutes only draw and the backend executor filters
  // them out, so a workflow of only those is empty here.
  useEffect(() => {
    if (hostGuest) return;
    if (!(latest.current.nodes || []).some(node => !isDrawingOnly(node))) {
      clearResolveReport();
      return;
    }
    const timer = setTimeout(() => {
      const open = latest.current;
      validate(open);
      void resolve(open);
    }, CHECK_DELAY_MS);
    return () => clearTimeout(timer);
  }, [contentKey, validate, resolve, clearResolveReport, hostGuest]);

  // A tab switch drops the previous tab's dependency report.
  useEffect(() => {
    clearResolveReport();
  }, [activeIndex, clearResolveReport]);

  useIssueSources({ workflow, objectInfo, resolveReport, resolve, localHost, hostChecks });
}
