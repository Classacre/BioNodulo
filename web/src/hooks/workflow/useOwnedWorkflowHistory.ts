import { useCallback, useEffect, useLayoutEffect, useRef } from 'react';
import type { Workflow } from '../../types';
import {
  workflowDocuments, type DocumentHistory, type WorkflowDocuments, type WorkflowHistorySnapshot,
} from '../../features/workflow/documents';

export type { WorkflowHistorySnapshot };

/** Opaque epoch: returning to the same owner never revives an older closure. */
export function useOwnershipEpoch(identity: string, accountId: string | null, invite: unknown): object {
  const current = useRef({ identity, accountId, invite });
  if (current.current.identity !== identity || current.current.accountId !== accountId || current.current.invite !== invite) {
    current.current = { identity, accountId, invite };
  }
  return current.current;
}

/**
 * The undo history of the document on screen. Every open document keeps its
 * own steps while its tab is open, so switching away and back loses none; the
 * steps belong to one owner epoch and are dropped when the owner changes.
 */
export function useOwnedWorkflowHistory({ owner, documentId, workflow, getViewport, apply, documents = workflowDocuments }: {
  owner: unknown;
  documentId: string;
  workflow: Workflow;
  getViewport: () => WorkflowHistorySnapshot['viewport'];
  apply: (value: WorkflowHistorySnapshot) => void;
  documents?: WorkflowDocuments;
}) {
  // One epoch per mounted editor and owner, so neither a remount nor the same
  // owner coming back finds steps recorded before.
  const epoch = useRef<{ owner: unknown } | null>(null);
  if (!epoch.current || epoch.current.owner !== owner) epoch.current = { owner };
  const latest = useRef({ getViewport, apply });
  const viewport = useCallback(() => latest.current.getViewport(), []);
  const current = useRef<DocumentHistory | null>(null);
  const session = documents.historyFor(epoch.current, documentId, workflow);
  if (current.current !== session) {
    // Switch during render: old DOM listeners and timers can fire before effect
    // cleanup and must find their document no longer current. What the
    // document being left had queued becomes its last step.
    if (current.current?.valid) current.current.settle(viewport);
    current.current = session;
    session.resume(workflow);
  }
  if (session.replaced) session.resume(workflow);
  else session.takeOutside(workflow, viewport);
  session.workflow = workflow;
  latest.current = { getViewport, apply };

  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);

  const isCurrent = useCallback(() => mounted.current && current.current === session && session.valid, [session]);

  const queuePatch = useCallback((patch: Partial<Workflow>): boolean => {
    if (!isCurrent()) return false;
    session.queue(patch, viewport);
    return true;
  }, [isCurrent, session, viewport]);

  const pushHistory = useCallback(() => {
    if (isCurrent()) session.push(viewport);
  }, [isCurrent, session, viewport]);

  /**
   * Several changes as one step: everything queued between begin and end.
   * End answers false when the document is no longer the one on screen, so
   * the changes made since begin were not taken.
   */
  const begin = useCallback(() => {
    if (isCurrent()) session.begin(viewport);
  }, [isCurrent, session, viewport]);
  const end = useCallback((): boolean => {
    if (!isCurrent()) return false;
    session.end(viewport);
    return true;
  }, [isCurrent, session, viewport]);

  const commitPatch = useCallback((patch: Partial<Pick<Workflow, 'nodes' | 'edges' | 'groups' | 'parameters'>>): boolean => {
    if (!isCurrent()) return false;
    // A discrete action must not merge into an earlier, still-debounced edit.
    session.begin(viewport);
    session.queue(patch, viewport);
    session.end(viewport);
    latest.current.apply(session.latest());
    return true;
  }, [isCurrent, session, viewport]);

  const move = useCallback((direction: -1 | 1) => {
    if (!isCurrent()) return;
    const value = session.move(direction, viewport);
    if (value && isCurrent()) latest.current.apply(value);
  }, [isCurrent, session, viewport]);
  const undo = useCallback(() => move(-1), [move]);
  const redo = useCallback(() => move(1), [move]);
  const canUndo = useCallback(() => isCurrent() && session.canUndo, [isCurrent, session]);
  const canRedo = useCallback(() => isCurrent() && session.canRedo, [isCurrent, session]);

  useEffect(() => {
    if (!session.hasPending) return;
    const timer = setTimeout(pushHistory, 350);
    return () => clearTimeout(timer);
  }, [workflow.nodes, workflow.edges, workflow.groups, workflow.parameters, session, pushHistory]);

  useEffect(() => {
    window.addEventListener('mouseup', pushHistory);
    window.addEventListener('keyup', pushHistory);
    return () => {
      window.removeEventListener('mouseup', pushHistory);
      window.removeEventListener('keyup', pushHistory);
    };
  }, [pushHistory]);

  // What documents.history.begin and end act on for callers outside React.
  useLayoutEffect(() => {
    documents.setActiveHistory(session, viewport);
    return () => documents.setActiveHistory(null);
  }, [documents, session, viewport]);

  return { queuePatch, pushHistory, commitPatch, undo, redo, canUndo, canRedo, begin, end, isCurrent };
}
