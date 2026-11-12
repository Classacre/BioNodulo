import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { useRef, useState, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { Dialog } from '../components/ui/Dialog';
import { useFocusTrap } from '../hooks/ui/useFocusTrap';
import { ConfirmDialogHost } from '../components/ui/ConfirmDialogHost';
import ContextMenu from '../components/canvas/ContextMenu';
import { confirmDialog } from '../state/dialogs';
import { hasOpenOverlay } from '../state/overlays';

// jsdom has no layout, so every element reports a null offsetParent and the
// trap would see nothing it can focus. Report the parent instead.
const offsetParent = Object.getOwnPropertyDescriptor(HTMLElement.prototype, 'offsetParent');
beforeAll(() => {
  Object.defineProperty(HTMLElement.prototype, 'offsetParent', {
    configurable: true,
    get(this: HTMLElement) { return this.parentElement; },
  });
});
afterAll(() => {
  if (offsetParent) Object.defineProperty(HTMLElement.prototype, 'offsetParent', offsetParent);
});
afterEach(() => cleanup());

const flushTimers = () => act(async () => { await new Promise(resolve => setTimeout(resolve, 0)); });
const escape = (target: Element | Document, init: KeyboardEventInit = {}) => fireEvent.keyDown(target, { key: 'Escape', ...init });

/** A page with a button that opens a dialog and a field behind it. */
function Page({
  dismissable = true,
  onBehindKey,
  children,
}: {
  dismissable?: boolean;
  onBehindKey?: (key: string) => void;
  children?: ReactNode;
}) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" onClick={() => setOpen(true)}>Open</button>
      <input aria-label="Behind" onKeyDown={event => onBehindKey?.(event.key)} />
      {open && (
        <Dialog title="Atlas" dismissable={dismissable} onClose={() => setOpen(false)}>
          <button type="button">First</button>
          <input aria-label="Inside" />
          {children}
          <button type="button">Last</button>
        </Dialog>
      )}
    </>
  );
}

function openDialog() {
  const opener = screen.getByRole('button', { name: 'Open' });
  opener.focus();
  fireEvent.click(opener);
  return opener;
}

describe('a modal dialog owns Escape and keyboard focus', () => {
  it('closes on Escape pressed before it moved focus into itself, and focus returns to the opener', () => {
    render(<Page />);
    const opener = openDialog();
    expect(screen.getByRole('dialog', { name: 'Atlas' })).toBeInTheDocument();
    expect(opener).toHaveFocus();

    escape(opener);

    expect(screen.queryByRole('dialog', { name: 'Atlas' })).not.toBeInTheDocument();
    expect(opener).toHaveFocus();
  });

  it('closes on Escape aimed at an element behind it, which never sees the key', async () => {
    const onBehindKey = vi.fn();
    render(<Page onBehindKey={onBehindKey} />);
    openDialog();
    await flushTimers();

    escape(screen.getByLabelText('Behind'));

    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(onBehindKey).not.toHaveBeenCalled();
  });

  it('keeps an Escape that closed it from the page behind, which listens on the window', async () => {
    const pageEscape = vi.fn();
    const onWindowKey = (event: KeyboardEvent) => { if (event.key === 'Escape') pageEscape(); };
    window.addEventListener('keydown', onWindowKey);
    try {
      render(<Page />);
      openDialog();
      await flushTimers();

      escape(screen.getByLabelText('Inside'));

      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
      expect(pageEscape).not.toHaveBeenCalled();
    } finally {
      window.removeEventListener('keydown', onWindowKey);
    }
  });

  it('closes on Escape when focus was lost to the page body', async () => {
    render(<Page />);
    openDialog();
    await flushTimers();
    (document.activeElement as HTMLElement).blur();

    escape(document.body);

    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('moves focus into itself once it is open', async () => {
    render(<Page />);
    openDialog();
    await flushTimers();
    expect(screen.getByRole('dialog')).toContainElement(document.activeElement as HTMLElement);
  });

  it('brings focus that lands behind it back to where it was inside', async () => {
    render(<Page />);
    openDialog();
    await flushTimers();
    const inside = screen.getByLabelText('Inside');
    inside.focus();

    screen.getByLabelText('Behind').focus();
    expect(inside).toHaveFocus();

    screen.getByRole('button', { name: 'Open' }).focus();
    expect(inside).toHaveFocus();
  });

  it('keeps a key typed behind it from reaching the page and takes focus back', async () => {
    const onBehindKey = vi.fn();
    render(<Page onBehindKey={onBehindKey} />);
    const opener = openDialog();

    fireEvent.keyDown(opener, { key: 'a' });
    fireEvent.keyDown(screen.getByLabelText('Behind'), { key: 'Enter' });

    expect(onBehindKey).not.toHaveBeenCalled();
    expect(screen.getByRole('dialog')).toContainElement(document.activeElement as HTMLElement);
  });

  it('cycles Tab and Shift+Tab inside, also from focus left behind it', async () => {
    render(<Page />);
    const opener = openDialog();
    const close = screen.getByRole('button', { name: /close/i });
    const last = screen.getByRole('button', { name: 'Last' });

    fireEvent.keyDown(opener, { key: 'Tab' });
    expect(close).toHaveFocus();

    fireEvent.keyDown(close, { key: 'Tab', shiftKey: true });
    expect(last).toHaveFocus();

    fireEvent.keyDown(last, { key: 'Tab' });
    expect(close).toHaveFocus();
  });

  it('does not close when it is not dismissable, wherever focus is', async () => {
    render(<Page dismissable={false} />);
    const opener = openDialog();
    await flushTimers();

    escape(opener);
    escape(screen.getByLabelText('Inside'));

    expect(screen.getByRole('dialog', { name: 'Atlas' })).toBeInTheDocument();
  });

  it('leaves Escape alone during IME composition and while the key repeats', async () => {
    render(<Page />);
    openDialog();
    await flushTimers();
    const inside = screen.getByLabelText('Inside');

    escape(inside, { isComposing: true });
    escape(inside, { keyCode: 229 });
    escape(inside, { repeat: true });

    expect(screen.getByRole('dialog', { name: 'Atlas' })).toBeInTheDocument();
  });

  it('lets a field inside that uses Escape for itself go first, one layer per press', async () => {
    function ClearingField() {
      const [value, setValue] = useState('query');
      return (
        <input
          aria-label="Combobox"
          value={value}
          onChange={event => setValue(event.target.value)}
          onKeyDown={event => {
            if (event.key === 'Escape' && value) {
              event.preventDefault();
              setValue('');
            }
          }}
        />
      );
    }
    render(<Page><ClearingField /></Page>);
    openDialog();
    await flushTimers();
    const field = screen.getByLabelText('Combobox');

    escape(field);
    expect(field).toHaveValue('');
    expect(screen.getByRole('dialog', { name: 'Atlas' })).toBeInTheDocument();

    escape(field);
    expect(screen.queryByRole('dialog', { name: 'Atlas' })).not.toBeInTheDocument();
  });

  it('closes a menu opened inside it first, then itself', async () => {
    function WithMenu() {
      const [menu, setMenu] = useState(false);
      return (
        <>
          <button type="button" onClick={() => setMenu(true)}>More</button>
          {menu && <ContextMenu x={0} y={0} items={[{ key: 'a', label: 'Item' }]} onClose={() => setMenu(false)} />}
        </>
      );
    }
    render(<Page><WithMenu /></Page>);
    openDialog();
    await flushTimers();
    const more = screen.getByRole('button', { name: 'More' });
    more.focus();
    fireEvent.click(more);
    expect(screen.getByRole('menu')).toBeInTheDocument();

    escape(more);
    expect(screen.queryByRole('menu')).not.toBeInTheDocument();
    expect(screen.getByRole('dialog', { name: 'Atlas' })).toBeInTheDocument();

    escape(more);
    expect(screen.queryByRole('dialog', { name: 'Atlas' })).not.toBeInTheDocument();
  });

  it('lets focus into a popup opened from inside it, which then owns Escape', async () => {
    const onPopupEscape = vi.fn();
    function WithPopup() {
      const [popup, setPopup] = useState(false);
      return (
        <>
          <button type="button" onClick={() => setPopup(true)}>Pick</button>
          {popup && createPortal(
            <div role="listbox" aria-label="Choices" onKeyDown={event => { if (event.key === 'Escape') onPopupEscape(); }}>
              <button type="button">Choice</button>
            </div>,
            document.body,
          )}
        </>
      );
    }
    render(<Page><WithPopup /></Page>);
    openDialog();
    await flushTimers();
    fireEvent.click(screen.getByRole('button', { name: 'Pick' }));
    const choice = screen.getByRole('button', { name: 'Choice' });

    choice.focus();
    expect(choice).toHaveFocus();

    escape(choice);
    expect(onPopupEscape).toHaveBeenCalledTimes(1);
    expect(screen.getByRole('dialog', { name: 'Atlas' })).toBeInTheDocument();
  });

  it('pulls focus back from a menu that was open behind it before it opened', async () => {
    render(
      <>
        {createPortal(<div role="menu"><button type="button">Stale item</button></div>, document.body)}
        <Page />
      </>,
    );
    openDialog();
    await flushTimers();
    const inside = screen.getByLabelText('Inside');
    inside.focus();

    screen.getByRole('button', { name: 'Stale item' }).focus();
    expect(inside).toHaveFocus();
  });

  describe('a stack of dialogs', () => {
    function Stack({ topDismissable = true }: { topDismissable?: boolean }) {
      const [lower, setLower] = useState(true);
      const [upper, setUpper] = useState(false);
      return (
        <>
          <button type="button">Page button</button>
          {lower && (
            <Dialog title="Lower" onClose={() => setLower(false)}>
              {/* The opener goes away once the upper dialog is open. */}
              {!upper && <button type="button" onClick={() => setUpper(true)}>Open upper</button>}
              <button type="button">Lower action</button>
            </Dialog>
          )}
          {upper && (
            <Dialog title="Upper" dismissable={topDismissable} onClose={() => setUpper(false)}>
              <button type="button">Upper action</button>
            </Dialog>
          )}
        </>
      );
    }

    it('closes the top one per Escape, wherever focus is', async () => {
      render(<Stack />);
      await flushTimers();
      const openUpper = screen.getByRole('button', { name: 'Open upper' });
      openUpper.focus();
      fireEvent.click(openUpper);
      await flushTimers();

      escape(screen.getByRole('button', { name: 'Page button' }));
      expect(screen.queryByRole('dialog', { name: 'Upper' })).not.toBeInTheDocument();
      expect(screen.getByRole('dialog', { name: 'Lower' })).toBeInTheDocument();
      // Its opener is gone, so focus goes to the dialog now on top.
      expect(screen.getByRole('dialog', { name: 'Lower' })).toContainElement(document.activeElement as HTMLElement);

      escape(screen.getByRole('button', { name: 'Page button' }));
      expect(screen.queryByRole('dialog', { name: 'Lower' })).not.toBeInTheDocument();
    });

    it('closes nothing when the top one is not dismissable, and keeps focus out of the lower one', async () => {
      render(<Stack topDismissable={false} />);
      await flushTimers();
      fireEvent.click(screen.getByRole('button', { name: 'Open upper' }));
      await flushTimers();
      const upperAction = screen.getByRole('button', { name: 'Upper action' });
      upperAction.focus();

      escape(screen.getByRole('button', { name: 'Lower action' }));
      escape(upperAction);
      expect(screen.getByRole('dialog', { name: 'Upper' })).toBeInTheDocument();
      expect(screen.getByRole('dialog', { name: 'Lower' })).toBeInTheDocument();

      screen.getByRole('button', { name: 'Lower action' }).focus();
      expect(upperAction).toHaveFocus();
    });
  });

  it('lets a confirmation above it take Escape and gives focus back to the dialog', async () => {
    let answer: Promise<boolean> | null = null;
    render(
      <>
        <Page>
          <button type="button" onClick={() => { answer = confirmDialog('Remove it?'); }}>Remove</button>
        </Page>
        <ConfirmDialogHost />
      </>,
    );
    openDialog();
    await flushTimers();
    const remove = screen.getByRole('button', { name: 'Remove' });
    remove.focus();
    act(() => { fireEvent.click(remove); });
    await flushTimers();
    const confirmation = screen.getByRole('dialog', { name: /confirm/i });
    expect(confirmation).toContainElement(document.activeElement as HTMLElement);

    escape(document.activeElement as HTMLElement);
    await flushTimers();

    await expect(answer).resolves.toBe(false);
    expect(screen.queryByText('Remove it?')).not.toBeInTheDocument();
    expect(screen.getByRole('dialog', { name: 'Atlas' })).toBeInTheDocument();
    expect(remove).toHaveFocus();
  });

  it('counts a focus-trapped modal without an overlay class as an open overlay for key bindings', () => {
    function Lightbox() {
      const [open, setOpen] = useState(true);
      const ref = useRef<HTMLElement>(null);
      useFocusTrap(ref, open, () => setOpen(false));
      return open ? <section ref={ref} role="dialog" aria-modal="true" aria-label="Preview"><button type="button">Download</button></section> : null;
    }
    render(<Lightbox />);
    expect(hasOpenOverlay()).toBe(true);
    escape(document.body);
    expect(screen.queryByRole('dialog', { name: 'Preview' })).not.toBeInTheDocument();
    expect(hasOpenOverlay()).toBe(false);
  });
});
