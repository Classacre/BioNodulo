import { useEffect } from 'react';
import { useAtomValue } from 'jotai';
import { activeRunProgressAtom, progressPercent, type RunProgress } from '../runs/runProgress';

const APP_NAME = 'BioNodulo';

/**
 * "[42%] • RNA-seq QC — BioNodulo": the progress of the open tab's run, a dot
 * for unsaved changes, the workflow's name. Long runs are left in the
 * background, and the browser tab or the taskbar still says how far they are.
 */
export function windowTitle(name: string, unsaved: boolean, progress: Pick<RunProgress, 'completed' | 'total'> | null): string {
  const run = progress ? `[${progressPercent(progress)}%] ` : '';
  return `${run}${unsaved ? '• ' : ''}${name} — ${APP_NAME}`;
}

/** Keeps document.title on the open workflow; the page's own title comes back on unmount. */
export function useWindowTitle(name: string, unsaved: boolean): void {
  const progress = useAtomValue(activeRunProgressAtom);
  const title = windowTitle(name, unsaved, progress);
  // Declared first, so it reads the title before the effect below replaces it.
  useEffect(() => {
    const original = document.title;
    return () => { document.title = original; };
  }, []);
  useEffect(() => {
    document.title = title;
  }, [title]);
}
