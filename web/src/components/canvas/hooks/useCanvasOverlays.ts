// Keeps the overlay rule (features/layout/canvasOverlayRule.ts) told what the
// person works on, through the watcher of canvasOverlaysWatch.ts, which is
// loaded once the canvas is on screen: the selection, the view coming to rest,
// the keyboard and the canvas's size each ask the rule again.
import { useCallback, useEffect, useRef, type RefObject } from 'react';
import { useOnViewportChange } from '@xyflow/react';
import type { OverlaysWatch } from './canvasOverlaysWatch';

interface OverlaysInput {
  hostRef: RefObject<HTMLDivElement | null>;
  /** The selected nodes and frames. */
  selectedIds: readonly string[];
}

export function useCanvasOverlays({ hostRef, selectedIds }: OverlaysInput): void {
  const selectedRef = useRef(selectedIds); selectedRef.current = selectedIds;
  const watch = useRef<OverlaysWatch | null>(null);
  const schedule = useCallback(() => watch.current?.schedule(), []);

  const selectionKey = selectedIds.join(' ');
  useEffect(() => { schedule(); }, [selectionKey, schedule]);
  useOnViewportChange({ onEnd: schedule });

  useEffect(() => {
    const host = hostRef.current;
    if (!host) return;
    let gone = false;
    void import('./canvasOverlaysWatch').then(({ watchCanvasOverlays }) => {
      if (!gone) watch.current = watchCanvasOverlays(host, () => selectedRef.current);
    });
    return () => {
      gone = true;
      watch.current?.stop();
      watch.current = null;
    };
  }, [hostRef]);
}
