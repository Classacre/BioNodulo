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

  it('stays inside the window when opened near its edge', () => {
    const rect = vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (this: HTMLElement) {
      return this.getAttribute('role') === 'menu'
        ? { x: 0, y: 0, left: 0, top: 0, right: 200, bottom: 120, width: 200, height: 120, toJSON: () => ({}) } as DOMRect
        : { x: 0, y: 0, left: 0, top: 0, right: 0, bottom: 0, width: 0, height: 0, toJSON: () => ({}) } as DOMRect;
    });
    try {
      render(<ContextMenu x={window.innerWidth - 10} y={window.innerHeight - 10} items={ITEMS} onClose={() => undefined} />);
      const menu = screen.getByRole('menu');
      expect(parseFloat(menu.style.left)).toBe(window.innerWidth - 200 - 4);
      expect(parseFloat(menu.style.top)).toBe(window.innerHeight - 120 - 4);
    } finally {
      rect.mockRestore();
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

  it('hide with a command that is not available here', () => {
    commands.setContext({ editorMode: true });
    render(<MenuButton items={[{ key: 'cache', commandId: 'cache.clear' }, { key: 'other', label: 'Other' }]} />);
    openMenu();
    expect(screen.getAllByRole('menuitem').map(item => item.textContent)).toEqual(['Other']);
  });
});
