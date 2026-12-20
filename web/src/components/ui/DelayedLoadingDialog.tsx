import { useEffect, useState, type ReactNode } from 'react';
import { Dialog } from './Dialog';
import { Spinner } from './Spinner';

// React keeps a Suspense fallback it has shown for at least 300 ms, so a
// surface whose code arrives at once still opens about 300 ms after it was
// asked for. The loading dialog waits past that, so such a surface opens with
// nothing drawn before it.
export const LOADING_DIALOG_DELAY_MS = 400;

/**
 * The fallback of a dialog whose code is on its way: nothing at first, then a
 * small dialog with its own close (and Escape), so a download that hangs never
 * holds the window.
 */
export function DelayedLoadingDialog({ title, onClose, footer }: { title: string; onClose: () => void; footer?: ReactNode }) {
  const [shown, setShown] = useState(false);
  useEffect(() => {
    const timer = setTimeout(() => setShown(true), LOADING_DIALOG_DELAY_MS);
    return () => clearTimeout(timer);
  }, []);
  if (!shown) return null;
  return (
    <Dialog title={title} size="sm" onClose={onClose} footer={footer}>
      <Spinner size="lg" label={title} />
    </Dialog>
  );
}
