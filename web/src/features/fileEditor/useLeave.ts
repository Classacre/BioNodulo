// The way out of a window in which a file can be edited: it asks the editor first.
import { useCallback, useRef, type RefObject } from 'react';

/** Set while a file is edited. Answers whether the window may close. */
export type Leave = RefObject<(() => Promise<boolean>) | null>;

export function useLeave(onClose: () => void): { leave: Leave; close: () => void } {
  const leave: Leave = useRef(null);
  const close = useCallback(() => {
    if (!leave.current) { onClose(); return; }
    void leave.current().then(may => { if (may) onClose(); });
  }, [onClose]);
  return { leave, close };
}
