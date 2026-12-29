// The shell of the full-window previews (image lightbox, HTML report, cloud
// output). A dark backdrop over the whole window that is itself the dialog:
// it takes a place on the dialog stack, traps focus, closes on Escape and on a
// click on the backdrop, and gives focus back when it closes.

import { useRef, type KeyboardEvent, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { useFocusTrap } from '../../hooks/ui/useFocusTrap';
import { useDialogStackPlace } from './Dialog';

interface FullscreenOverlayProps {
  /** Names the dialog for assistive technology. */
  label: string;
  onClose: () => void;
  children: ReactNode;
  /** Keys the preview handles itself (arrow keys to page through images). */
  onKeyDown?: (event: KeyboardEvent<HTMLDivElement>) => void;
}

export function FullscreenOverlay({ label, onClose, children, onKeyDown }: FullscreenOverlayProps) {
  const ref = useRef<HTMLDivElement>(null);
  const { zIndex, isTop } = useDialogStackPlace();
  useFocusTrap(ref, true, onClose);

  if (typeof document === 'undefined') return null;
  // Focusable itself, so a click on the image or the backdrop leaves focus in
  // the overlay (not on the page body) and its keys keep working.
  return createPortal(
    <div
      ref={ref}
      className="fullscreen-overlay"
      role="dialog"
      aria-modal="true"
      aria-label={label}
      tabIndex={-1}
      style={{ zIndex }}
      onKeyDown={onKeyDown}
      onClick={event => { if (event.target === event.currentTarget && isTop) onClose(); }}
    >
      {children}
    </div>,
    document.body,
  );
}

export default FullscreenOverlay;
