// The camera each workflow tab was left at. It is kept by the document store
// (workflowDocuments.viewport and setViewport, stored in this browser), so a
// tab shows what it showed when it is opened again: after a switch to another
// tab, after it was closed and reopened, and after a reload. The canvas says
// where its view came to rest; that is written 300 ms later, and at once when
// the tab is left or the page goes away.

import { useEffect, useMemo, useState } from 'react';
import { workflowDocuments, type DocumentViewport, type WorkflowDocuments } from '../workflow/documents';

export const VIEWPORT_SAVE_DELAY_MS = 300;

/** What the canvas is given to restore and report the camera of the open tab. */
export interface ViewportPerTab {
  /** Where the tab's canvas was left, also before the last reload; null when it never was. */
  savedViewport(workflowId: string): DocumentViewport | null;
  /** The canvas is leaving the tab for another one: its camera is written now. */
  onLeaveWorkflow(workflowId: string, viewport: DocumentViewport): void;
  /** The tab's camera came to rest after a pan, a zoom or a fit. */
  onViewportChange(workflowId: string, viewport: DocumentViewport): void;
}

/**
 * Collects camera changes and writes the last one of each tab once they
 * pause. A tab that got another id meanwhile (a draft whose cloud row was
 * created) is written under the id it goes by now.
 */
export class ViewportWriter {
  private readonly pending = new Map<string, DocumentViewport>();
  private timer: ReturnType<typeof setTimeout> | null = null;

  constructor(private readonly documents: WorkflowDocuments) {}

  note(workflowId: string, viewport: DocumentViewport): void {
    this.pending.set(workflowId, viewport);
    if (this.timer !== null) clearTimeout(this.timer);
    this.timer = setTimeout(this.flush, VIEWPORT_SAVE_DELAY_MS);
  }

  write(workflowId: string, viewport: DocumentViewport): void {
    this.pending.delete(workflowId);
    this.documents.setViewport(this.documents.currentId(workflowId), viewport);
  }

  flush = (): void => {
    if (this.timer !== null) clearTimeout(this.timer);
    this.timer = null;
    const pending = [...this.pending];
    this.pending.clear();
    for (const [workflowId, viewport] of pending) this.documents.setViewport(this.documents.currentId(workflowId), viewport);
  };
}

export function useViewportPerTab(documents: WorkflowDocuments = workflowDocuments): ViewportPerTab {
  const [writer] = useState(() => new ViewportWriter(documents));
  useEffect(() => {
    const onHidden = () => { if (document.visibilityState === 'hidden') writer.flush(); };
    const unregister = documents.onFlush(writer.flush);
    window.addEventListener('pagehide', writer.flush);
    document.addEventListener('visibilitychange', onHidden);
    return () => {
      unregister();
      window.removeEventListener('pagehide', writer.flush);
      document.removeEventListener('visibilitychange', onHidden);
      writer.flush();
    };
  }, [writer, documents]);
  return useMemo(() => ({
    savedViewport: workflowId => documents.viewport(workflowId),
    onLeaveWorkflow: (workflowId, viewport) => writer.write(workflowId, viewport),
    onViewportChange: (workflowId, viewport) => writer.note(workflowId, viewport),
  }), [writer, documents]);
}
