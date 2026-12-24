import { useEffect, useRef, useState, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { useFocusTrap } from '../../hooks/ui/useFocusTrap';
import { Dialog, useDialogStackPlace } from './Dialog';
import { Spinner } from './Spinner';

// React keeps a Suspense fallback it has shown for at least 300 ms, so a
// surface whose code arrives at once still opens about 300 ms after it was
// asked for. The loading dialog waits past that, so such a surface opens with
// nothing drawn before it.
export const LOADING_DIALOG_DELAY_MS = 400;

/**
 * What stands in for the dialog before anything is drawn: a modal layer over
 * the page that nobody sees. Keys and clicks stop at it instead of acting on
 * the workflow behind the dialog that was asked for, and Escape cancels it.
 */
function PendingLayer({ onClose }: { onClose: () => void }) {
  const ref = useRef<HTMLDivElement>(null);
  const { zIndex } = useDialogStackPlace();
  useFocusTrap(ref, true, onClose);
  return createPortal(
    <div ref={ref} className="modal-pending" tabIndex={-1} aria-busy="true" style={{ zIndex }} />,
    document.body,
  );
}

/**
 * The fallback of a dialog whose code is on its way: nothing to see at first,
 * then a small dialog with its own close (and Escape), so a download that
 * hangs never holds the window.
 */
export function DelayedLoadingDialog({ title, onClose, footer }: { title: string; onClose: () => void; footer?: ReactNode }) {
  const [shown, setShown] = useState(false);
  useEffect(() => {
    const timer = setTimeout(() => setShown(true), LOADING_DIALOG_DELAY_MS);
    return () => clearTimeout(timer);
  }, []);
  if (!shown) return <PendingLayer onClose={onClose} />;
  return (
    <Dialog title={title} size="sm" onClose={onClose} footer={footer}>
      <div className="dialog-loading"><Spinner size="lg" label={title} /></div>
    </Dialog>
  );
}
