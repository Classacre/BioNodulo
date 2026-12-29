import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { StrictMode, useEffect, useRef, useState, type ReactNode } from 'react';
import { getDefaultStore, useAtomValue } from 'jotai';
import { createPortal } from 'react-dom';
import { Dialog } from '../components/ui/Dialog';
import { useFocusTrap } from '../hooks/ui/useFocusTrap';
import { ConfirmDialogHost } from '../components/ui/ConfirmDialogHost';
import { Tooltip } from '../components/ui/Tooltip';
import ContextMenu from '../components/ui/ContextMenu';
import AuthDialog from '../collab/AuthDialog';
import ShareDialog from '../collab/ShareDialog';
import { collabRequestsAtom } from '../state/collabSession';
import { confirmDialog, promptDialog } from '../state/dialogs';
import { hasOpenOverlay } from '../state/overlays';
import '../i18n';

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

  it('lets copy and scroll keys aimed at the body keep their default action and leaves focus there', async () => {
    const pageKey = vi.fn();
    const onWindowKey = (event: KeyboardEvent) => pageKey(event.key);
    window.addEventListener('keydown', onWindowKey);
    try {
      render(<Page />);
      openDialog();
      await flushTimers();
      // A click on text inside the dialog leaves focus on the body.
      (document.activeElement as HTMLElement).blur();
      expect(document.body).toHaveFocus();

      expect(fireEvent.keyDown(document.body, { key: 'Control', ctrlKey: true })).toBe(true);
      expect(fireEvent.keyDown(document.body, { key: 'c', ctrlKey: true })).toBe(true);
      expect(fireEvent.keyDown(document.body, { key: ' ' })).toBe(true);
      expect(fireEvent.keyDown(document.body, { key: 'PageDown' })).toBe(true);

      expect(document.body).toHaveFocus();
      expect(screen.getByRole('dialog', { name: 'Atlas' })).toBeInTheDocument();
      expect(pageKey).not.toHaveBeenCalled();
    } finally {
      window.removeEventListener('keydown', onWindowKey);
    }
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

  describe('surfaces that take focus while a dialog is open', () => {
    // The overlay's z-index is the modal token plus the dialog's depth on the stack.
    const zIndexOf = (dialog: HTMLElement) => Number(/\+ (\d+)\)$/.exec((dialog.parentElement as HTMLElement).style.zIndex)?.[1]);

    /** The share dialog asks a signed-out user to sign in, as App wires it. */
    function ShareWhileSignedOut({ onLogin = () => undefined, blurOpener = false }: { onLogin?: (name: string) => void; blurOpener?: boolean }) {
      const [share, setShare] = useState(true);
      const [signIn, setSignIn] = useState(false);
      // The Share dialog asks the session for a link; a session that finds
      // nobody signed in opens the sign-in dialog.
      const requests = useAtomValue(collabRequestsAtom);
      useEffect(() => {
        if (!requests.some(request => request.type === 'create')) return;
        getDefaultStore().set(collabRequestsAtom, []);
        // A browser drops focus from a button that becomes disabled, as
        // "Create link" does while it works.
        if (blurOpener) (document.activeElement as HTMLElement | null)?.blur();
        setSignIn(true);
      }, [requests, blurOpener]);
      return (
        <>
          <button type="button">Page button</button>
          <ShareDialog workflowId={null} isOpen={share} onClose={() => setShare(false)} />
          <AuthDialog isOpen={signIn} cloud onLogin={onLogin} onClose={() => setSignIn(false)} />
        </>
      );
    }

    it('opens the sign-in dialog above the share dialog that asked for it, with a field that takes typing', async () => {
      const user = userEvent.setup();
      const onLogin = vi.fn();
      render(<ShareWhileSignedOut onLogin={onLogin} />);
      await flushTimers();
      const share = screen.getByRole('dialog', { name: 'Share workflow' });
      const createLink = screen.getByRole('button', { name: 'Create link' });

      await user.click(createLink);
      const signIn = await screen.findByRole('dialog', { name: 'Join collaboration' });
      await flushTimers();
      expect(zIndexOf(signIn)).toBeGreaterThan(zIndexOf(share));
      const field = screen.getByPlaceholderText('For example, Ada');
      expect(field).toHaveFocus();

      await user.type(field, 'Ada');
      expect(field).toHaveValue('Ada');
      expect(field).toHaveFocus();

      // Focus pushed back into the share dialog returns to the sign-in field.
      createLink.focus();
      expect(field).toHaveFocus();

      await user.keyboard('{Enter}');
      expect(onLogin).toHaveBeenCalledWith('Ada');
    });

    it('closes only the sign-in dialog on Escape and gives focus back to the button that asked', async () => {
      const user = userEvent.setup();
      render(<ShareWhileSignedOut />);
      await flushTimers();
      const createLink = screen.getByRole('button', { name: 'Create link' });
      await user.click(createLink);
      await screen.findByRole('dialog', { name: 'Join collaboration' });
      await flushTimers();

      await user.keyboard('{Escape}');
      expect(screen.queryByRole('dialog', { name: 'Join collaboration' })).not.toBeInTheDocument();
      expect(screen.getByRole('dialog', { name: 'Share workflow' })).toBeInTheDocument();
      expect(createLink).toHaveFocus();

      await user.keyboard('{Escape}');
      expect(screen.queryByRole('dialog', { name: 'Share workflow' })).not.toBeInTheDocument();
    });

    it('gives focus back to the button that asked also when it lost focus while busy and effects ran twice', async () => {
      const user = userEvent.setup();
      render(<StrictMode><ShareWhileSignedOut blurOpener /></StrictMode>);
      await flushTimers();
      const createLink = screen.getByRole('button', { name: 'Create link' });
      await user.click(createLink);
      await screen.findByRole('dialog', { name: 'Join collaboration' });
      await flushTimers();
      expect(screen.getByPlaceholderText('For example, Ada')).toHaveFocus();

      await user.keyboard('{Escape}');
      expect(screen.queryByRole('dialog', { name: 'Join collaboration' })).not.toBeInTheDocument();
      expect(createLink).toHaveFocus();
    });

    it('opens the sign-in dialog from the page with its field focused, and Escape returns focus to the opener', async () => {
      const user = userEvent.setup();
      function FromPage() {
        const [open, setOpen] = useState(false);
        return (
          <>
            <button type="button" onClick={() => setOpen(true)}>Sign in</button>
            <AuthDialog isOpen={open} onLogin={() => undefined} onClose={() => setOpen(false)} />
          </>
        );
      }
      render(<FromPage />);
      const opener = screen.getByRole('button', { name: 'Sign in' });
      await user.click(opener);
      await flushTimers();
      const field = screen.getByPlaceholderText('For example, Ada');
      expect(field).toHaveFocus();
      await user.type(field, 'Grace');
      expect(field).toHaveValue('Grace');

      await user.keyboard('{Escape}');
      expect(screen.queryByRole('dialog', { name: 'Join collaboration' })).not.toBeInTheDocument();
      expect(opener).toHaveFocus();

      // Opening it again starts with an empty field.
      await user.click(opener);
      await flushTimers();
      expect(screen.getByPlaceholderText('For example, Ada')).toHaveValue('');
    });

    it('lets a prompt above it take typing and Escape, then gives focus back', async () => {
      const user = userEvent.setup();
      let answer: Promise<string | null> | null = null;
      render(
        <>
          <Page>
            <button type="button" onClick={() => { answer = promptDialog('Name the tab'); }}>Rename</button>
          </Page>
          <ConfirmDialogHost />
        </>,
      );
      openDialog();
      await flushTimers();
      const rename = screen.getByRole('button', { name: 'Rename' });
      await user.click(rename);
      await flushTimers();
      const prompt = screen.getByRole('dialog', { name: 'Enter details' });
      const field = prompt.querySelector('input') as HTMLInputElement;
      expect(field).toHaveFocus();

      await user.type(field, 'Run 2');
      expect(field).toHaveValue('Run 2');

      await user.keyboard('{Escape}');
      await flushTimers();
      await expect(answer).resolves.toBeNull();
      expect(screen.getByRole('dialog', { name: 'Atlas' })).toBeInTheDocument();
      expect(rename).toHaveFocus();
    });

    it('keeps a select inside it usable', async () => {
      const user = userEvent.setup();
      render(
        <Page>
          <select aria-label="Format" defaultValue="bam">
            <option value="bam">BAM</option>
            <option value="vcf">VCF</option>
          </select>
        </Page>,
      );
      openDialog();
      await flushTimers();
      const select = screen.getByLabelText('Format');
      await user.selectOptions(select, 'vcf');
      expect(select).toHaveValue('vcf');
      expect(select).toHaveFocus();

      await user.keyboard('{Escape}');
      expect(screen.queryByRole('dialog', { name: 'Atlas' })).not.toBeInTheDocument();
    });

    it('shows a tooltip for a control inside it without taking focus from it', async () => {
      render(
        <Page>
          <Tooltip content="Runs every node" delay={0}><button type="button">Run all</button></Tooltip>
        </Page>,
      );
      openDialog();
      await flushTimers();
      const runAll = screen.getByRole('button', { name: 'Run all' });
      act(() => { runAll.focus(); });
      await flushTimers();
      expect(screen.getByRole('tooltip')).toHaveTextContent('Runs every node');
      expect(runAll).toHaveFocus();

      escape(runAll);
      expect(screen.queryByRole('dialog', { name: 'Atlas' })).not.toBeInTheDocument();
    });
  });
});
