import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { useRef, useState } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { Menu, type MenuItem } from '../components/ui/Menu';
import ContextMenu from '../components/ui/ContextMenu';
import { installTestCommands, type TestCommands } from './helpers/commands';
import '../i18n';

const flushFrames = () => act(async () => { await new Promise(resolve => setTimeout(resolve, 20)); });

/** A menu button with its menu, the way TopBar and the Nodes panel wire one. */
function MenuButton({ items, onToggle }: { items: MenuItem[]; onToggle?: () => void }) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLButtonElement>(null);
  return (
    <>
      <button type="button" ref={ref} aria-haspopup="menu" onClick={() => { onToggle?.(); setOpen(value => !value); }}>Options</button>
      <button type="button">Elsewhere</button>
      {open && <Menu items={items} anchorRef={ref} onClose={() => setOpen(false)} />}
    </>
  );
}

function openMenu() {
  const trigger = screen.getByRole('button', { name: 'Options' });
  trigger.focus();
  fireEvent.click(trigger);
  return trigger;
}

const ITEMS: MenuItem[] = [
  { key: 'rename', label: 'Rename' },
  { key: 'locked', label: 'Locked', disabled: true },
  { key: 'duplicate', label: 'Duplicate' },
  { key: 'sep', kind: 'separator' },
  { key: 'heading', kind: 'label', label: 'Danger zone' },
  { key: 'delete', label: 'Delete', danger: true },
];

afterEach(() => cleanup());

describe('Menu', () => {
  it('renders in document.body and starts on its first enabled item', () => {
    const { container } = render(<MenuButton items={ITEMS} />);
    openMenu();
    const menu = screen.getByRole('menu');
    expect(container.contains(menu)).toBe(false);
    expect(menu.parentElement).toBe(document.body);
    expect(screen.getByRole('menuitem', { name: 'Rename' })).toHaveFocus();
    expect(screen.getAllByRole('separator')).toHaveLength(1);
    expect(screen.getByText('Danger zone')).not.toHaveAttribute('role', 'menuitem');
  });

  it('moves focus with the arrow keys, Home and End, skipping disabled items and wrapping', () => {
    render(<MenuButton items={ITEMS} />);
    openMenu();
    const rename = screen.getByRole('menuitem', { name: 'Rename' });
    const duplicate = screen.getByRole('menuitem', { name: 'Duplicate' });
    const remove = screen.getByRole('menuitem', { name: 'Delete' });

    fireEvent.keyDown(rename, { key: 'ArrowDown' });
    expect(duplicate).toHaveFocus();
    fireEvent.keyDown(duplicate, { key: 'ArrowDown' });
    expect(remove).toHaveFocus();
    fireEvent.keyDown(remove, { key: 'ArrowDown' });
    expect(rename).toHaveFocus();
    fireEvent.keyDown(rename, { key: 'ArrowUp' });
    expect(remove).toHaveFocus();
    fireEvent.keyDown(remove, { key: 'Home' });
    expect(rename).toHaveFocus();
    fireEvent.keyDown(rename, { key: 'End' });
    expect(remove).toHaveFocus();
  });

  it('closes on Escape and gives focus back to its button', () => {
    render(<MenuButton items={ITEMS} />);
    const trigger = openMenu();

    fireEvent.keyDown(screen.getByRole('menuitem', { name: 'Duplicate' }), { key: 'Escape' });

    expect(screen.queryByRole('menu')).not.toBeInTheDocument();
    expect(trigger).toHaveFocus();
  });

  it('closes on a press outside, and leaves a press on its button to the button', () => {
    const onToggle = vi.fn();
    render(<MenuButton items={ITEMS} onToggle={onToggle} />);
    const trigger = openMenu();
    expect(onToggle).toHaveBeenCalledTimes(1);

    // The button's own click closes it: the press does not close and reopen it.
    fireEvent.mouseDown(trigger);
    expect(screen.getByRole('menu')).toBeInTheDocument();
    fireEvent.click(trigger);
    expect(screen.queryByRole('menu')).not.toBeInTheDocument();

    openMenu();
    fireEvent.mouseDown(screen.getByRole('button', { name: 'Elsewhere' }));
    expect(screen.queryByRole('menu')).not.toBeInTheDocument();
  });

  it('runs an item, closes, and gives focus back before the action runs', () => {
    let focusedWhenRun: Element | null = null;
    const items: MenuItem[] = [{ key: 'open', label: 'Open dialog', onClick: () => { focusedWhenRun = document.activeElement; } }];
    render(<MenuButton items={items} />);
    const trigger = openMenu();

    fireEvent.click(screen.getByRole('menuitem', { name: 'Open dialog' }));

    // A dialog the action opens notes the button as where focus returns.
    expect(focusedWhenRun).toBe(trigger);
    expect(screen.queryByRole('menu')).not.toBeInTheDocument();
  });

  it('marks checkbox and radio items, and keeps the menu open for an item that asks to', () => {
    const toggle = vi.fn();
    const items: MenuItem[] = [
      { key: 'preview', kind: 'checkbox', label: 'Dry run', checked: true, keepOpen: true, onClick: toggle },
      { key: 'manual', kind: 'radio', label: 'Manual', checked: false },
      { key: 'instant', kind: 'radio', label: 'Instant', checked: true },
    ];
    render(<MenuButton items={items} />);
    openMenu();

    expect(screen.getByRole('menuitemcheckbox', { name: /Dry run/ })).toHaveAttribute('aria-checked', 'true');
    expect(screen.getByRole('menuitemradio', { name: /Manual/ })).toHaveAttribute('aria-checked', 'false');
    expect(screen.getByRole('menuitemradio', { name: /Instant/ })).toHaveAttribute('aria-checked', 'true');

    fireEvent.click(screen.getByRole('menuitemcheckbox', { name: /Dry run/ }));
    expect(toggle).toHaveBeenCalledTimes(1);
    expect(screen.getByRole('menu')).toBeInTheDocument();
  });

  it('draws the mark of a checkbox or radio item that is off, so it still reads as a toggle', () => {
    const items: MenuItem[] = [
      { key: 'preview', kind: 'checkbox', label: 'Dry run', checked: false },
      { key: 'cache', kind: 'checkbox', label: 'Cache', checked: true },
      { key: 'manual', kind: 'radio', label: 'Manual', checked: false },
      { key: 'plain', label: 'Plain' },
    ];
    render(<MenuButton items={items} />);
    openMenu();
    const mark = (name: string) => screen.getByRole(/Manual/.test(name) ? 'menuitemradio' : 'menuitemcheckbox', { name })
      .querySelector('.bio-context-item-mark');
    expect(mark('Dry run')).toHaveAttribute('data-checked', 'false');
    expect(mark('Cache')).toHaveAttribute('data-checked', 'true');
    expect(mark('Manual')).toHaveAttribute('data-kind', 'radio');
    expect(screen.getByRole('menuitem', { name: 'Plain' }).querySelector('.bio-context-item-mark')).toBeNull();
  });

  it('includes the buttons of a custom row in the arrow-key order', () => {
    const items: MenuItem[] = [
      { key: 'stepper', kind: 'custom', render: () => <div><button type="button">Fewer</button><button type="button">More</button></div> },
      { key: 'sheet', label: 'From sheet' },
    ];
    render(<MenuButton items={items} />);
    openMenu();
    expect(screen.getByRole('button', { name: 'Fewer' })).toHaveFocus();
    fireEvent.keyDown(screen.getByRole('button', { name: 'Fewer' }), { key: 'ArrowDown' });
    expect(screen.getByRole('button', { name: 'More' })).toHaveFocus();
    fireEvent.keyDown(screen.getByRole('button', { name: 'More' }), { key: 'ArrowDown' });
    expect(screen.getByRole('menuitem', { name: 'From sheet' })).toHaveFocus();
  });

  it('opens a submenu with ArrowRight and returns to its row with ArrowLeft', async () => {
    const pick = vi.fn();
    const items: MenuItem[] = [
      { key: 'first', label: 'First' },
      { key: 'inputs', label: 'Add input', children: [{ key: 'reads', label: 'reads', onClick: pick }, { key: 'index', label: 'index' }] },
    ];
    render(<MenuButton items={items} />);
    openMenu();
    const row = screen.getByRole('menuitem', { name: 'Add input' });
    row.focus();

    fireEvent.keyDown(row, { key: 'ArrowRight' });
    await flushFrames();
    expect(row).toHaveAttribute('aria-expanded', 'true');
    const reads = screen.getByRole('menuitem', { name: 'reads' });
    expect(reads).toHaveFocus();

    // Arrows in the submenu stay in it.
    fireEvent.keyDown(reads, { key: 'ArrowDown' });
    expect(screen.getByRole('menuitem', { name: 'index' })).toHaveFocus();

    fireEvent.keyDown(screen.getByRole('menuitem', { name: 'index' }), { key: 'ArrowLeft' });
    expect(screen.queryByRole('menuitem', { name: 'reads' })).not.toBeInTheDocument();
    expect(row).toHaveFocus();
  });

  it('closes only the submenu on Escape, back on its row, and the menu on the next Escape', async () => {
    const items: MenuItem[] = [
      { key: 'first', label: 'First' },
      { key: 'theme', label: 'Theme', children: [{ key: 'light', label: 'Light' }, { key: 'dark', label: 'Dark' }] },
    ];
    render(<MenuButton items={items} />);
    const trigger = openMenu();
    const row = screen.getByRole('menuitem', { name: 'Theme' });
    row.focus();
    fireEvent.keyDown(row, { key: 'ArrowRight' });
    await flushFrames();
    expect(screen.getByRole('menuitem', { name: 'Light' })).toHaveFocus();

    fireEvent.keyDown(screen.getByRole('menuitem', { name: 'Light' }), { key: 'Escape' });
    expect(screen.queryByRole('menuitem', { name: 'Light' })).not.toBeInTheDocument();
    expect(screen.getByRole('menuitem', { name: 'First' })).toBeInTheDocument();
    expect(row).toHaveFocus();
    expect(row).toHaveAttribute('aria-expanded', 'false');

    fireEvent.keyDown(row, { key: 'Escape' });
    expect(screen.queryByRole('menu')).not.toBeInTheDocument();
    expect(trigger).toHaveFocus();
  });

  // jsdom lays nothing out: a menu is as large as the test says. Drawn, the
  // opening animation scales it a little: placing it by the drawn size put
  // its last row on the window's edge.
  function sized(width: number, height: number) {
    const size = (axis: 'offsetWidth' | 'offsetHeight', value: number) =>
      vi.spyOn(HTMLElement.prototype, axis, 'get').mockImplementation(function (this: HTMLElement) {
        return this.getAttribute('role') === 'menu' ? value : 0;
      });
    const spies = [size('offsetWidth', width), size('offsetHeight', height),
      vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (this: HTMLElement) {
        const drawn = this.getAttribute('role') === 'menu' ? { width: width * 0.98, height: height * 0.98 } : { width: 0, height: 0 };
        return { x: 0, y: 0, left: 0, top: 0, right: drawn.width, bottom: drawn.height, ...drawn, toJSON: () => ({}) } as DOMRect;
      })];
    return () => spies.forEach(spy => spy.mockRestore());
  }

  it('opens up and to the left of a point near the bottom right corner of the window, by its whole size', () => {
    const restore = sized(200, 300);
    try {
      render(<ContextMenu x={window.innerWidth - 10} y={window.innerHeight - 10} items={ITEMS} onClose={() => undefined} />);
      const menu = screen.getByRole('menu');
      expect(parseFloat(menu.style.left)).toBe(window.innerWidth - 10 - 200);
      expect(parseFloat(menu.style.top)).toBe(window.innerHeight - 10 - 300);
    } finally {
      restore();
    }
  });

  it('opens below and to the right of a point where there is room, and keeps its padding inside the window when there is room nowhere', () => {
    const restore = sized(200, 300);
    try {
      const view = render(<ContextMenu x={100} y={50} items={ITEMS} onClose={() => undefined} />);
      expect(parseFloat(screen.getByRole('menu').style.left)).toBe(100);
      expect(parseFloat(screen.getByRole('menu').style.top)).toBe(50);
      view.unmount();
      // Taller than the room above and below the point: held 8 px inside the bottom edge.
      render(<ContextMenu x={100} y={window.innerHeight - 200} items={ITEMS} onClose={() => undefined} />);
      const top = parseFloat(screen.getByRole('menu').style.top);
      if (window.innerHeight - 200 - 300 >= 8) expect(top).toBe(window.innerHeight - 200 - 300);
      else expect(top + 300).toBeLessThanOrEqual(window.innerHeight - 8);
    } finally {
      restore();
    }
  });
});

describe('Menu items bound to commands', () => {
  let commands: TestCommands;
  beforeEach(() => { commands = installTestCommands(); });
  afterEach(() => { commands.dispose(); });

  it('show the command title and shortcut and run the command', () => {
    render(<MenuButton items={[{ key: 'export', commandId: 'workflow.export' }]} />);
    openMenu();
    const item = screen.getByRole('menuitem', { name: /Export/ });
    expect(item.querySelector('.bio-context-item-hint')?.textContent).toMatch(/E/);

    fireEvent.click(item);
    expect(commands.services.openDialog).toHaveBeenCalledWith('export');
  });

  it('name the row by the command title alone and carry the binding as aria-keyshortcuts', () => {
    render(<MenuButton items={[{ key: 'export', commandId: 'workflow.export' }, { key: 'doctor', commandId: 'workflow.doctor' }]} />);
    openMenu();
    // An exact name: the shortcut beside the title is not read out as part of it.
    const item = screen.getByRole('menuitem', { name: 'Export workflow' });
    expect(item).toHaveAttribute('aria-keyshortcuts', 'Control+E');
    expect(item.querySelector('.bio-context-item-hint')).toHaveAttribute('aria-hidden', 'true');
    expect(screen.getByRole('menuitem', { name: 'Run workflow doctor' })).not.toHaveAttribute('aria-keyshortcuts');
  });

  it('hide with a command that is not available here', () => {
    commands.setContext({ editorMode: true });
    render(<MenuButton items={[{ key: 'cache', commandId: 'cache.clear' }, { key: 'other', label: 'Other' }]} />);
    openMenu();
    expect(screen.getAllByRole('menuitem').map(item => item.textContent)).toEqual(['Other']);
  });
});
