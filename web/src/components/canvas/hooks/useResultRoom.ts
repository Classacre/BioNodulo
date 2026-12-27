// The nodes of the level on screen where they are drawn: those below a step
// that grew by its results stand lower (model/resultRoom.ts, which loads with
// the first results).
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useReactFlow } from '@xyflow/react';
import { atom, useAtomValue } from 'jotai';
import { resultSizeKey, resultSizesAtom } from '../../../features/runFeedback/resultSizes';
import { canvasRunAtom, isActiveRun } from '../../../state/runs';
import type { WorkflowNode } from '../../../types';
import { notifyCodeLoadFailure } from '../../../utils/codeLoadNotice';
import { NODE_WIDTH } from '../../../utils/nodeLayout';

type RoomUnit = typeof import('../model/resultRoom');

const runGoesOnAtom = atom(get => {
  const run = get(canvasRunAtom);
  return run !== null && isActiveRun(run);
});

export interface ResultRoom {
  /** The nodes where they are drawn; the list itself when no result needs room. */
  shown: WorkflowNode[];
  /** An edit made on `shown`, as it goes into the workflow. */
  toWrite: (next: WorkflowNode[]) => WorkflowNode[];
}

export function useResultRoom(nodes: WorkflowNode[], workflowId: string, path: string[]): ResultRoom {
  const level = [workflowId, ...path].join('\n');
  const rf = useReactFlow();
  const sizes = useAtomValue(resultSizesAtom);
  const running = useAtomValue(runGoesOnAtom);
  const [unit, setUnit] = useState<RoomUnit | null>(null);
  const wanted = sizes.size > 0 && !unit;
  useEffect(() => {
    if (wanted) void import('../model/resultRoom').then(loaded => setUnit(loaded), notifyCodeLoadFailure);
  }, [wanted]);
  // A step loses its results when it runs again. The steps below wait for the
  // new ones where they are instead of moving up and down again.
  const held = useRef<{ level: string; room: Map<string, number> }>({ level, room: new Map() });
  const shown = useMemo(() => {
    if (!unit) return nodes;
    if (!running || held.current.level !== level) held.current = { level, room: new Map() };
    const { room } = held.current;
    return unit.makeRoom(nodes, node => {
      const measured = rf.getNode(node.id)?.measured;
      const width = measured?.width ?? node.ui?.width ?? NODE_WIDTH;
      const height = measured?.height ?? node.ui?.height ?? 80;
      const size = node.ui?.collapsed ? undefined : sizes.get(resultSizeKey(workflowId, node.id));
      if (!size) return { width, height, rest: height };
      const grown = Math.max(size.height - size.rest, room.get(node.id) ?? 0);
      if (running) room.set(node.id, grown);
      return { width, height: size.rest + grown, rest: size.rest };
    });
  }, [nodes, sizes, running, workflowId, level, rf, unit]);
  const latest = useRef({ nodes, shown, unit });
  latest.current = { nodes, shown, unit };
  const toWrite = useCallback((next: WorkflowNode[]) => {
    const now = latest.current;
    return now.unit ? now.unit.placesToWrite(next, now.shown, now.nodes) : next;
  }, []);
  return { shown, toWrite };
}
