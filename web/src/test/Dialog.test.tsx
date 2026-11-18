import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { useRef, useState } from 'react';
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest';

// jsdom has no layout, so every element reports a null offsetParent and the
// focus trap would see nothing it can focus. Report the parent instead.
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

const flushTimers = () => act(async () => { await new Promise(resolve => setTimeout(resolve, 0)); });
/** The overlay's z-index is the modal token plus the dialog's depth on the stack. */
const stackDepth = (dialog: HTMLElement) => Number(/\+ (\d+)\)$/.exec((dialog.parentElement as HTMLElement).style.zIndex)?.[1]);

describe('Dialog primitive', () => {
  afterEach(async () => {
    const { setLanguage } = await import('../i18n');
    cleanup();
    await setLanguage('en');
  });

  it('renders dialog semantics and localized close control', async () => {
    const { setLanguage } = await import('../i18n');
    const { Dialog } = await import('../components/ui/Dialog');
    const onClose = vi.fn();

    await setLanguage('es');

    render(
      <Dialog
        title="Exportar"
        header={<p>Opciones</p>}
        footer={<button type="button">Guardar</button>}
        onClose={onClose}
      >
        <p>Contenido</p>
      </Dialog>,
    );

    const dialog = screen.getByRole('dialog', { name: 'Exportar' });
    expect(dialog).toHaveAttribute('aria-modal', 'true');
    expect(screen.getByText('Opciones')).toBeInTheDocument();
    expect(screen.getByText('Contenido')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Guardar' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Cerrar' })).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Cerrar' }));

    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it('honors backdrop and Escape dismissal options independently', async () => {
    const { Dialog } = await import('../components/ui/Dialog');
    const onClose = vi.fn();

    render(
      <Dialog title="Settings" dismissOnBackdrop={false} onClose={onClose}>
        <button type="button">Focusable</button>
      </Dialog>,
    );

    const dialog = screen.getByRole('dialog', { name: 'Settings' });
    fireEvent.click(dialog.parentElement as HTMLElement);
    expect(onClose).not.toHaveBeenCalled();

    fireEvent.keyDown(dialog, { key: 'Escape' });
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it('blocks all close paths when dismissable is false', async () => {
    const { Dialog } = await import('../components/ui/Dialog');
    const onClose = vi.fn();

    render(
      <Dialog title="Confirm install" dismissable={false} onClose={onClose}>
        <button type="button">Install</button>
      </Dialog>,
    );

    const dialog = screen.getByRole('dialog', { name: 'Confirm install' });
    expect(screen.queryByRole('button', { name: 'Close' })).not.toBeInTheDocument();

    fireEvent.click(dialog.parentElement as HTMLElement);
    fireEvent.keyDown(dialog, { key: 'Escape' });

    expect(onClose).not.toHaveBeenCalled();
  });

  it('dismisses only the top dialog on Escape when dialogs are stacked', async () => {
    const { Dialog } = await import('../components/ui/Dialog');
    const onParentClose = vi.fn();
    const onChildClose = vi.fn();

    render(
      <>
        <Dialog title="Parent dialog" onClose={onParentClose}>
          Parent body
        </Dialog>
        <Dialog title="Child dialog" onClose={onChildClose}>
          Child body
        </Dialog>
      </>,
    );

    const parent = screen.getByRole('dialog', { name: 'Parent dialog' });
    const child = screen.getByRole('dialog', { name: 'Child dialog' });

    expect(parent.parentElement?.style.zIndex).toBe('calc(var(--z-modal, 1000) + 0)');
    expect(stackDepth(child)).toBeGreaterThan(stackDepth(parent));

    // The top dialog owns Escape wherever focus is, also inside the one below.
    fireEvent.keyDown(parent, { key: 'Escape' });
    expect(onParentClose).not.toHaveBeenCalled();
    expect(onChildClose).toHaveBeenCalledTimes(1);

    fireEvent.keyDown(child, { key: 'Escape' });
    expect(onParentClose).not.toHaveBeenCalled();
    expect(onChildClose).toHaveBeenCalledTimes(2);
  });

  it('renders over the page in document.body, sized and placed by its props', async () => {
    const { Dialog } = await import('../components/ui/Dialog');
    const { container } = render(
      <div className="panel-with-contained-layout">
        <Dialog title="Palette" size="lg" placement="top" role="alertdialog" onClose={() => undefined}>
          Body
        </Dialog>
      </div>,
    );

    const dialog = screen.getByRole('alertdialog', { name: 'Palette' });
    expect(container.contains(dialog)).toBe(false);
    expect(dialog.parentElement?.parentElement).toBe(document.body);
    expect(dialog).toHaveClass('modal-content', 'modal-size-lg');
    expect(dialog.parentElement).toHaveClass('modal-overlay', 'modal-placement-top');
  });

  it('leaves out the title row on request but keeps the title as its name', async () => {
    const { Dialog } = await import('../components/ui/Dialog');
    render(<Dialog title="Command palette" hideTitle onClose={() => undefined}>Body</Dialog>);

    const dialog = screen.getByRole('dialog', { name: 'Command palette' });
    expect(dialog.querySelector('.modal-header')).toBeNull();
    expect(screen.queryByRole('button', { name: 'Close' })).not.toBeInTheDocument();
  });

  it('starts on the element named by initialFocus, as a ref or a selector', async () => {
    const { Dialog } = await import('../components/ui/Dialog');
    function WithRef() {
      const ref = useRef<HTMLInputElement>(null);
      return (
        <Dialog title="Rename" initialFocus={ref} onClose={() => undefined}>
          <button type="button">First</button>
          <input aria-label="Name" ref={ref} />
        </Dialog>
      );
    }
    render(<WithRef />);
    await flushTimers();
    expect(screen.getByLabelText('Name')).toHaveFocus();
    cleanup();

    render(
      <Dialog title="Remove" initialFocus="[data-cancel]" onClose={() => undefined}>
        <button type="button">Remove</button>
        <button type="button" data-cancel>Cancel</button>
      </Dialog>,
    );
    await flushTimers();
    expect(screen.getByRole('button', { name: 'Cancel' })).toHaveFocus();
  });

  it('gives focus back to what opened it when it closes', async () => {
    const { Dialog } = await import('../components/ui/Dialog');
    function Opener() {
      const [open, setOpen] = useState(false);
      return (
        <>
          <button type="button" onClick={() => setOpen(true)}>Open</button>
          {open && <Dialog title="Settings" onClose={() => setOpen(false)}><button type="button">Inside</button></Dialog>}
        </>
      );
    }
    render(<Opener />);
    const opener = screen.getByRole('button', { name: 'Open' });
    opener.focus();
    fireEvent.click(opener);
    await flushTimers();
    expect(screen.getByRole('dialog', { name: 'Settings' })).toContainElement(document.activeElement as HTMLElement);

    fireEvent.keyDown(document.activeElement as HTMLElement, { key: 'Escape' });
    expect(screen.queryByRole('dialog', { name: 'Settings' })).not.toBeInTheDocument();
    expect(opener).toHaveFocus();
  });

  it('stays open when a press that started inside it ends on the backdrop', async () => {
    const { Dialog } = await import('../components/ui/Dialog');
    const onClose = vi.fn();
    render(<Dialog title="Export" onClose={onClose}><p>Select this text</p></Dialog>);
    const dialog = screen.getByRole('dialog', { name: 'Export' });
    const overlay = dialog.parentElement as HTMLElement;

    fireEvent.mouseDown(screen.getByText('Select this text'));
    fireEvent.click(overlay);
    expect(onClose).not.toHaveBeenCalled();

    fireEvent.mouseDown(overlay);
    fireEvent.click(overlay);
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});

describe('FullscreenOverlay', () => {
  afterEach(() => cleanup());

  it('is the dialog, closes on Escape and on its backdrop, and gives focus back', async () => {
    const { FullscreenOverlay } = await import('../components/ui/FullscreenOverlay');
    function Preview() {
      const [open, setOpen] = useState(false);
      return (
        <>
          <button type="button" onClick={() => setOpen(true)}>Open preview</button>
          {open && (
            <FullscreenOverlay label="plot.png" onClose={() => setOpen(false)}>
              <button type="button">Save</button>
            </FullscreenOverlay>
          )}
        </>
      );
    }
    render(<Preview />);
    const opener = screen.getByRole('button', { name: 'Open preview' });
    opener.focus();
    fireEvent.click(opener);
    await flushTimers();
    const overlay = screen.getByRole('dialog', { name: 'plot.png' });
    expect(overlay).toHaveAttribute('aria-modal', 'true');
    expect(overlay.parentElement).toBe(document.body);
    expect(screen.getByRole('button', { name: 'Save' })).toHaveFocus();

    fireEvent.keyDown(screen.getByRole('button', { name: 'Save' }), { key: 'Escape' });
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(opener).toHaveFocus();

    fireEvent.click(opener);
    await flushTimers();
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(screen.getByRole('dialog')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('dialog'));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('cycles Tab through fixed-position controls, which have no offsetParent', async () => {
    const { FullscreenOverlay } = await import('../components/ui/FullscreenOverlay');
    render(
      <FullscreenOverlay label="plot.png" onClose={() => undefined}>
        <button type="button">Close</button>
        <button type="button">Save</button>
      </FullscreenOverlay>,
    );
    const close = screen.getByRole('button', { name: 'Close' });
    const save = screen.getByRole('button', { name: 'Save' });
    // A position: fixed button: no offsetParent, but a box on screen.
    Object.defineProperty(close, 'offsetParent', { configurable: true, get: () => null });
    close.getClientRects = () => [{ width: 32, height: 32 }] as unknown as DOMRectList;
    save.focus();

    fireEvent.keyDown(save, { key: 'Tab' });
    expect(close).toHaveFocus();
  });
});
