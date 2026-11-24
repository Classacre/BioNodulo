import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { renderToStaticMarkup } from 'react-dom/server';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import HelpMenu from '../components/layout/HelpMenu';
import Icon from '../components/ui/Icon';
import { KeyboardShortcutsModal } from '../components/ui/KeyboardShortcutsModal';
import { setLanguage } from '../i18n';
import { setSetting } from '../settings/store';
import { RELEASE_NOTES_URL, REPORT_ISSUE_URL } from '../utils/links';
import { installTestCommands, type TestCommands } from './helpers/commands';

const EXTERNAL_ICON = renderToStaticMarkup(<Icon name="external" size={15} />);

function press(init: KeyboardEventInit, target: EventTarget = document.body): KeyboardEvent {
  const event = new KeyboardEvent('keydown', { bubbles: true, cancelable: true, ...init });
  act(() => { target.dispatchEvent(event); });
  return event;
}

const QUESTION_MARK = { key: '?', code: 'Slash', shiftKey: true } satisfies KeyboardEventInit;

describe('the Help menu', () => {
  let commands: TestCommands;
  let open: ReturnType<typeof vi.spyOn>;

  beforeEach(async () => {
    await setLanguage('en');
    commands = installTestCommands();
    open = vi.spyOn(window, 'open').mockImplementation(() => null);
  });

  afterEach(() => {
    commands.dispose();
    open.mockRestore();
    setSetting('bionodulo.canvas.panOnScroll', true);
  });

  function openMenu(): HTMLElement {
    if (!screen.queryByRole('button', { name: 'Help' })) render(<HelpMenu />);
    const button = screen.getByRole('button', { name: 'Help' });
    expect(button).toHaveAttribute('aria-haspopup', 'menu');
    fireEvent.click(button);
    expect(button).toHaveAttribute('aria-expanded', 'true');
    return screen.getByRole('menu', { name: 'Help' });
  }

  it('lists the five help entries, the pages that leave the editor marked as external', () => {
    const menu = openMenu();
    const items = within(menu).getAllByRole('menuitem');
    expect(items.map(item => item.querySelector('.bio-context-item-label')?.textContent)).toEqual([
      'Welcome', 'Keyboard shortcuts', 'Documentation', 'Release notes', 'Report a problem',
    ]);
    const external = items.map(item => item.querySelector('.bio-context-item-icon')?.innerHTML === EXTERNAL_ICON);
    expect(external).toEqual([false, false, true, true, true]);
    // The shortcut each entry has is shown beside it.
    expect(items[1]).toHaveTextContent('Shift+/');
    expect(items[2]).toHaveTextContent('Ctrl+6');
  });

  it('opens the dialogs in the editor and the pages in the browser', () => {
    fireEvent.click(within(openMenu()).getByRole('menuitem', { name: /Welcome/ }));
    expect(commands.services.openDialog).toHaveBeenLastCalledWith('gettingStarted');
    expect(screen.queryByRole('menu')).not.toBeInTheDocument();

    fireEvent.click(within(openMenu()).getByRole('menuitem', { name: /Keyboard shortcuts/ }));
    expect(commands.services.openDialog).toHaveBeenLastCalledWith('shortcuts');

    fireEvent.click(within(openMenu()).getByRole('menuitem', { name: /Documentation/ }));
    expect(open).toHaveBeenLastCalledWith('https://docs.bionodulo.com/', '_blank', 'noopener,noreferrer');
    fireEvent.click(within(openMenu()).getByRole('menuitem', { name: /Release notes/ }));
    expect(open).toHaveBeenLastCalledWith(RELEASE_NOTES_URL, '_blank', 'noopener,noreferrer');
    fireEvent.click(within(openMenu()).getByRole('menuitem', { name: /Report a problem/ }));
    expect(open).toHaveBeenLastCalledWith(REPORT_ISSUE_URL, '_blank', 'noopener,noreferrer');
  });

  it('opens the shortcut sheet on ?, but not while a text field has focus', () => {
    const event = press(QUESTION_MARK);
    expect(event.defaultPrevented).toBe(true);
    expect(commands.services.openDialog).toHaveBeenCalledExactlyOnceWith('shortcuts');

    const field = document.createElement('input');
    document.body.appendChild(field);
    try {
      const typed = press(QUESTION_MARK, field);
      expect(typed.defaultPrevented).toBe(false);
      expect(commands.services.openDialog).toHaveBeenCalledTimes(1);
    } finally {
      field.remove();
    }
  });

  it('answers ? from layouts that type it with another key', () => {
    press({ key: '?', code: 'Minus', shiftKey: true });
    expect(commands.services.openDialog).toHaveBeenCalledExactlyOnceWith('shortcuts');
  });
});

describe('the shortcut sheet', () => {
  let commands: TestCommands;

  beforeEach(async () => {
    await setLanguage('en');
    commands = installTestCommands();
  });

  afterEach(() => {
    commands.dispose();
    setSetting('bionodulo.canvas.panOnScroll', true);
  });

  function gestureRows(): string[][] {
    const section = document.querySelector('.bn-ui-gesture-section');
    if (!section) return [];
    return [...section.querySelectorAll('.bn-ui-gesture-row')].map(row => [...row.children].map(cell => cell.textContent ?? ''));
  }

  it('ends with a Mouse and touchpad section after the commands', () => {
    render(<KeyboardShortcutsModal onClose={() => undefined} />);
    const titles = [...document.querySelectorAll('.bn-ui-shortcut-section-title')].map(title => title.textContent);
    expect(titles.at(-1)).toBe('Mouse and touchpad');
    expect(gestureRows()).toEqual([
      ['Pan the canvas', 'Scroll, middle-drag or Space+drag'],
      ['Zoom', 'Ctrl+scroll or pinch'],
      ['Select several nodes', 'Drag on empty canvas'],
      ['Add to the selection', 'Shift+click, Ctrl+click or Cmd+click'],
      ['Add a node', 'Double-click empty canvas'],
      ['Add a node and connect it', 'Drag a link from a port into empty space'],
      ['Move the selected nodes', 'Arrow keys'],
      ['Duplicate the selection', 'Alt+drag a selected node'],
      ['Rename a node or group', 'Double-click its title'],
      ['Go to the next field of a node', 'Tab (Shift+Tab goes back)'],
      ['Finish editing a field', 'Enter (Escape puts it back)'],
    ]);
  });

  it('describes panning and zooming as the scroll setting has them', () => {
    setSetting('bionodulo.canvas.panOnScroll', false);
    render(<KeyboardShortcutsModal onClose={() => undefined} />);
    expect(gestureRows().slice(0, 2)).toEqual([
      ['Pan the canvas', 'Middle-drag or Space+drag'],
      ['Zoom', 'Scroll or pinch'],
    ]);
  });

  it('filters the gestures with the search box', () => {
    render(<KeyboardShortcutsModal onClose={() => undefined} />);
    fireEvent.change(screen.getByRole('textbox', { name: 'Search keyboard shortcuts' }), { target: { value: 'pinch' } });
    expect(gestureRows().map(([label]) => label)).toEqual(['Zoom']);
  });
});
