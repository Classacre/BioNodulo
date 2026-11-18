// The one modal shell. Every modal surface renders through it (or through
// FullscreenOverlay for full-window previews), so they share one behaviour:
// rendered over the page in document.body, a backdrop, role="dialog" or
// "alertdialog" with aria-modal, a place on the dialog stack (a dialog opened
// from another draws above it and only the top one answers Escape), a focus
// trap, an optional first focus, and focus given back when it closes.

import { useId, useLayoutEffect, useRef, useState, type CSSProperties, type ReactNode, type RefObject } from 'react';
import { createPortal } from 'react-dom';
import { useTranslation } from 'react-i18next';
import { useFocusTrap } from '../../hooks/ui/useFocusTrap';
import {
  pushDialog,
  popDialog,
  dialogZIndex,
  isTopDialog,
  subscribeDialogStack,
} from '../../state/dialogStack';

export type DialogSize = 'sm' | 'md' | 'lg' | 'full';
export type DialogPlacement = 'center' | 'top' | 'side';

export interface DialogProps {
  /** Visible label / aria-label. */
  title: string;
  /** Optional sub-header content (description, tabs, ...). */
  header?: ReactNode;
  /** Footer row, typically Cancel / Confirm buttons. */
  footer?: ReactNode;
  children: ReactNode;
  /** Called when the user dismisses the dialog (backdrop, ESC, X button). */
  onClose: () => void;
  /** Suppress backdrop-click close. ESC still works unless `dismissable=false`. */
  dismissOnBackdrop?: boolean;
  /** Disable all close paths (use for confirm-required flows). */
  dismissable?: boolean;
  /** Width class: sm 440, md 600 (default), lg 820, full (the window less a margin). */
  size?: DialogSize;
  /** Centred (default), near the top like a command palette, or a sheet on the right edge. */
  placement?: DialogPlacement;
  /** 'alertdialog' for a message that interrupts the user and needs an answer. */
  role?: 'dialog' | 'alertdialog';
  /** Exact width in px, for the few dialogs that need one; overrides `size`. */
  width?: number;
  /** Max height. Defaults to '80vh'. */
  maxHeight?: string | number;
  /** Hide the close (×) button. */
  hideCloseButton?: boolean;
  /** Leave out the title row; the title still names the dialog for assistive technology. */
  hideTitle?: boolean;
  /**
   * What gets focus when the dialog opens: an element, or a selector matched
   * inside the dialog. Without it the first focusable element does, unless the
   * dialog's content already moved focus inside.
   */
  initialFocus?: RefObject<HTMLElement | null> | string;
  /** Id of the element that describes the dialog (aria-describedby). */
  describedBy?: string;
  /** Extra className on the inner content. */
  className?: string;
  /** Extra inline styles on the inner content. */
  style?: CSSProperties;
}

/**
 * Put a modal surface on the dialog stack while it is mounted. Returns its
 * z-index, which ladders above every dialog mounted before it, and whether it
 * is the top one; both stay live as dialogs open and close.
 */
export function useDialogStackPlace(): { zIndex: string; isTop: boolean } {
  const id = useId();
  const [, setStackVersion] = useState(0);

  // Subscribe before registering so the initial push updates top/z-index
  // state. Layout effects, so a dialog opened from another is on the stack
  // (and drawn above it) before the browser paints it.
  useLayoutEffect(() => subscribeDialogStack(() => setStackVersion(v => v + 1)), []);

  useLayoutEffect(() => {
    pushDialog(id);
    return () => popDialog(id);
  }, [id]);

  return { zIndex: dialogZIndex(id), isTop: isTopDialog(id) };
}

function resolveInitialFocus(container: HTMLElement, target: DialogProps['initialFocus']): HTMLElement | null {
  if (!target) return null;
  if (typeof target === 'string') return container.querySelector<HTMLElement>(target);
  return target.current;
}

export function Dialog({
  title,
  header,
  footer,
  children,
  onClose,
  dismissOnBackdrop = true,
  dismissable = true,
  size = 'md',
  placement = 'center',
  role = 'dialog',
  width,
  maxHeight = '80vh',
  hideCloseButton = false,
  hideTitle = false,
  initialFocus,
  describedBy,
  className,
  style,
}: DialogProps) {
  const { t } = useTranslation();
  const dialogRef = useRef<HTMLDivElement>(null);
  const { zIndex, isTop } = useDialogStackPlace();
  // A press that starts inside the dialog and is released over the backdrop
  // (selecting text, dragging a slider past the edge) is not a backdrop click.
  const pressStartedInside = useRef(false);

  // The trap makes this dialog a modal layer: Escape reaches only the topmost
  // layer, so a stack of modals closes one layer at a time.
  useFocusTrap(dialogRef, true, dismissable ? onClose : undefined);

  // After the trap, which has noted what to give focus back to on close.
  const initialFocusRef = useRef(initialFocus);
  useLayoutEffect(() => {
    const container = dialogRef.current;
    const target = container ? resolveInitialFocus(container, initialFocusRef.current) : null;
    target?.focus({ preventScroll: true });
  }, []);

  const handleBackdrop = () => {
    const startedInside = pressStartedInside.current;
    pressStartedInside.current = false;
    if (startedInside || !dismissable || !dismissOnBackdrop || !isTop) return;
    onClose();
  };

  if (typeof document === 'undefined') return null;

  const sizeClass = width === undefined ? ` modal-size-${size}` : '';
  return createPortal(
    <div
      className={`modal-overlay modal-placement-${placement}`}
      onMouseDown={event => { if (event.target === event.currentTarget) pressStartedInside.current = false; }}
      onClick={event => { if (event.target === event.currentTarget) handleBackdrop(); }}
      style={{ zIndex }}
    >
      <div
        ref={dialogRef}
        className={`modal-content${sizeClass} ${className || ''}`.trim()}
        role={role}
        aria-modal="true"
        aria-label={title}
        aria-describedby={describedBy}
        style={{ ...(width === undefined ? {} : { width }), maxHeight, ...(style || {}) }}
        onMouseDown={() => { pressStartedInside.current = true; }}
        onClick={() => { pressStartedInside.current = false; }}
      >
        {!hideTitle && (
          <div className="modal-header">
            <span>{title}</span>
            {!hideCloseButton && dismissable && (
              <button
                type="button"
                className="modal-close"
                onClick={onClose}
                aria-label={t('common.close')}
              >
                ×
              </button>
            )}
          </div>
        )}
        {header && <div className="modal-subheader">{header}</div>}
        <div className="modal-body">{children}</div>
        {footer && <div className="modal-footer">{footer}</div>}
      </div>
    </div>,
    document.body,
  );
}

export default Dialog;
