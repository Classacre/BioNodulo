import { useEffect, useRef, type RefObject } from 'react';
import { logError } from '../../state/logging';
import type { CloudRows } from './cloudSaveQueue';
import type { OpenWorkflow } from './openWorkflow';

/** Keeps the open tab of the hosted editor at what is saved elsewhere (followSaved.ts, loaded with the first one). */
export function useFollowSaved({ rows, restored, member, id, workflows, readRuns }: {
  /** Null outside the hosted editor. */
  rows: CloudRows | null;
  /** The tabs of last time are open and belong to the current account and team. */
  restored: boolean;
  /** The account and the team this person works as; null for a guest on a share link. */
  member: { teamId: string | undefined } | null;
  id: string | undefined;
  workflows: Readonly<RefObject<OpenWorkflow[]>>;
  readRuns: () => Promise<boolean>;
}): void {
  const runs = useRef(readRuns);
  runs.current = readRuns;
  const queue = rows?.queue, adopt = rows?.adopt;
  const enabled = restored && Boolean(member?.teamId);
  useEffect(() => {
    if (!enabled || !queue || !adopt || !id) return;
    let stop = () => {};
    let left = false;
    import('./followSaved').then(({ followSaved }) => {
      if (!left) stop = followSaved({ id, queue, adopt, tab: () => workflows.current.find(wf => wf.id === id), readRuns: () => runs.current() });
    }).catch((error: unknown) => logError('workflow.follow', error));
    return () => { left = true; stop(); };
  }, [enabled, queue, adopt, id, workflows]);
}
