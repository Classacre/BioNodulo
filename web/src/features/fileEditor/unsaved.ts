// Whether changes of a file are not saved yet. The browser asks before the
// page goes, and the desktop shell, whose window closes without asking the
// page, reads the mark (UNSAVED_FILE_SCRIPT in
// desktop/src-tauri/src/main_window.rs).
import { useLayoutEffect } from 'react';

export const UNSAVED_FILE_MARK = 'data-unsaved-file';

export function useUnsavedMark(unsaved: boolean): void {
  useLayoutEffect(() => {
    if (!unsaved) return undefined;
    const ask = (event: BeforeUnloadEvent) => { event.preventDefault(); event.returnValue = ''; };
    window.addEventListener('beforeunload', ask);
    document.documentElement.setAttribute(UNSAVED_FILE_MARK, '');
    return () => {
      window.removeEventListener('beforeunload', ask);
      document.documentElement.removeAttribute(UNSAVED_FILE_MARK);
    };
  }, [unsaved]);
}
