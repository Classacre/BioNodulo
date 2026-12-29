// Pasting a file (an image, a recording, any file blob on the clipboard) with
// Ctrl+V outside a text field uploads it to the workspace and adds an Input
// File node that reads it, in the middle of the view, selected. The canvas
// paste command leaves a clipboard that holds files to this listener.
import { useEffect, useRef } from 'react';
import type { ObjectInfo } from '../../types';
import { notifyCodeLoadFailure } from '../../utils/codeLoadNotice';
import type { ActiveWorkflowTarget } from './createNode';

/** The files on a paste aimed at the page, not at a field that takes text. */
function pastedFiles(event: ClipboardEvent): File[] {
  const target = event.target as HTMLElement | null;
  if (target) {
    const tag = target.tagName.toLowerCase();
    if (tag === 'input' || tag === 'textarea' || tag === 'select' || target.isContentEditable) return [];
  }
  const files: File[] = [];
  for (const item of Array.from(event.clipboardData?.items ?? [])) {
    if (item.kind !== 'file') continue;
    const file = item.getAsFile();
    if (file) files.push(file);
  }
  return files;
}

export function useMediaPaste({ objectInfo, target }: { objectInfo: ObjectInfo; target: ActiveWorkflowTarget }): void {
  const latest = useRef({ objectInfo, target });
  latest.current = { objectInfo, target };
  useEffect(() => {
    const handler = (event: ClipboardEvent) => {
      const files = pastedFiles(event);
      if (files.length === 0) return;
      event.preventDefault();
      // The history of the tab the paste was made in: a tab switched to during the upload refuses the add.
      const { objectInfo: catalogue, target: pastedInto } = latest.current;
      void import('./workspaceFileNodes').then(unit => unit.addPastedFiles(files, catalogue, pastedInto), notifyCodeLoadFailure);
    };
    window.addEventListener('paste', handler);
    return () => window.removeEventListener('paste', handler);
  }, []);
}
