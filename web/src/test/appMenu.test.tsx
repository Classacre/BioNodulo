import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { APP_MENU, LATER_IDS, SEPARATOR, appMenuCommandIds, visibleEntries } from '../commands/appMenu';
import { getCommand, registerCommands } from '../commands/registry';
import AppMenu from '../components/layout/AppMenu';
import { setLanguage } from '../i18n';
import { setKeybinding } from '../state/keybindings';
import { COMMAND_GROUPS } from '../state/commandPalette';
import { applyPalette, getActivePaletteId, setActivePaletteId } from '../state/palettes';
import { setSetting } from '../settings/store';
import { installTestCommands, type TestCommands } from './helpers/commands';

const flushFrames = () => act(async () => { await new Promise(resolve => setTimeout(resolve, 20)); });

function menuButton() {
  return screen.getByRole('button', { name: 'Menu' });
}

/** Opens the application menu and one of its five menus; returns that submenu. */
async function openSection(name: string): Promise<HTMLElement> {
  if (!screen.queryByRole('menu', { name: 'Menu' })) fireEvent.click(menuButton());
  const row = within(screen.getByRole('menu', { name: 'Menu' })).getByRole('menuitem', { name });
  row.focus();
  fireEvent.keyDown(row, { key: 'ArrowRight' });
  await flushFrames();
  return screen.getByRole('menu', { name });
}

function rowNames(menu: HTMLElement): string[] {
  return Array.from(menu.children).map(child => {
    if (child.getAttribute('role') === 'separator') return SEPARATOR;
    return child.querySelector(':scope > button .bio-context-item-label')?.textContent ?? '';
  });
}

describe('the application menu structure', () => {
  let commands: TestCommands;
  beforeEach(() => { commands = installTestCommands(); });
  afterEach(() => { commands.dispose(); });

  it('names only commands that are registered, or that a later part of the editor registers', () => {
    const ids = appMenuCommandIds();
    expect(new Set(ids).size).toBe(ids.length);
    const unknown = ids.filter(id => !getCommand(id) && !LATER_IDS.includes(id));
    expect(unknown).toEqual([]);
    // A later id that has been registered must leave the list, or the list hides typos.
    expect(LATER_IDS.filter(id => getCommand(id))).toEqual([]);
    expect(LATER_IDS.filter(id => !ids.includes(id))).toEqual([]);
  });

  it('has the five menus, with the features that used to live only in the palette', () => {
    expect(APP_MENU.map(section => section.id)).toEqual(['file', 'edit', 'view', 'run', 'help']);
    const ids = (section: string) => appMenuCommandIds(APP_MENU.find(candidate => candidate.id === section)!.items);
    expect(ids('run')).toEqual(expect.arrayContaining(['workflow.run', 'run.stop', 'workflow.doctor']));
    expect(ids('edit')).toEqual(expect.arrayContaining([
      'canvas.undo', 'canvas.redo', 'canvas.copy', 'canvas.paste', 'canvas.align.left', 'canvas.distribute.h',
      'edit.bulkParams', 'workflow.insertSnippet', 'workflow.saveSnippet', 'edit.autoLayout',
    ]));
    expect(ids('view')).toEqual(expect.arrayContaining(['view.toggleMinimap', 'view.fitAll', 'rail.nodes', 'console.toggle', 'runs.toggle']));
    expect(ids('help')).toEqual(['help.gettingStarted', 'help.shortcuts', 'rail.help', 'help.releaseNotes', 'help.reportIssue']);
  });

  it('drops hidden entries, the groups they empty and the separators left over', () => {
    const entries = [
      SEPARATOR, 'a', SEPARATOR, 'hidden', SEPARATOR, 'b',
      { id: 'empty', titleKey: 'x', items: ['hidden', SEPARATOR, 'hidden'] },
      { id: 'kept', titleKey: 'y', items: ['hidden', SEPARATOR, 'c', SEPARATOR] },
      SEPARATOR, 'hidden', SEPARATOR,
    ];
    expect(visibleEntries(entries, id => id !== 'hidden')).toEqual([
      'a', SEPARATOR, 'b', { id: 'kept', titleKey: 'y', items: ['c'] },
    ]);
    expect(visibleEntries(['hidden', SEPARATOR, 'hidden'], id => id !== 'hidden')).toEqual([]);
  });
});

describe('AppMenu', () => {
  let commands: TestCommands;
  const startPalette = getActivePaletteId();

  beforeEach(async () => {
    await setLanguage('en');
    commands = installTestCommands();
  });
  afterEach(() => {
    commands.dispose();
    setActivePaletteId(startPalette);
    applyPalette(startPalette);
    setSetting('bionodulo.showMinimap', true);
  });

  it('opens File, Edit, View, Run and Help from the logo button', () => {
    render(<AppMenu />);
    const button = menuButton();
    expect(button).toHaveAttribute('aria-haspopup', 'menu');
    expect(button).toHaveAttribute('aria-expanded', 'false');

    fireEvent.click(button);
    expect(button).toHaveAttribute('aria-expanded', 'true');
    const names = within(screen.getByRole('menu', { name: 'Menu' })).getAllByRole('menuitem').map(item => item.textContent);
    expect(names).toEqual(['File', 'Edit', 'View', 'Run', 'Help']);

    fireEvent.click(button);
    expect(screen.queryByRole('menu')).not.toBeInTheDocument();
  });

  it('shows each command with its title and the binding in effect, and runs it', async () => {
    render(<AppMenu />);
    const file = await openSection('File');
    const exportRow = within(file).getByRole('menuitem', { name: 'Export workflow' });
    expect(exportRow.querySelector('.bio-context-item-hint')).toHaveTextContent('Ctrl+E');

    act(() => setKeybinding('workflow.export', 'Alt+X'));
    expect(within(file).getByRole('menuitem', { name: 'Export workflow' }).querySelector('.bio-context-item-hint'))
      .toHaveTextContent('Alt+X');

    fireEvent.click(within(file).getByRole('menuitem', { name: 'Export workflow' }));
    expect(commands.services.openDialog).toHaveBeenCalledExactlyOnceWith('export');
    expect(screen.queryByRole('menu')).not.toBeInTheDocument();
    expect(menuButton()).toHaveFocus();
  });

  it('gives Workflow Doctor, bulk edit, snippets and the minimap toggle a row', async () => {
    render(<AppMenu />);
    const run = await openSection('Run');
    fireEvent.click(within(run).getByRole('menuitem', { name: 'Run workflow doctor' }));
    expect(commands.services.openDialog).toHaveBeenLastCalledWith('doctor');

    const edit = await openSection('Edit');
    expect(within(edit).getByRole('menuitem', { name: 'Bulk edit parameters (selection)...' })).toBeInTheDocument();
    expect(within(edit).getByRole('menuitem', { name: 'Insert snippet...' })).toBeInTheDocument();
    // A snippet is made of the selection: with nothing selected the row cannot act.
    expect(within(edit).getByRole('menuitem', { name: 'Save selection as snippet' })).toBeDisabled();
    fireEvent.keyDown(edit, { key: 'Escape' });
    act(() => commands.setContext({ hasSelection: true }));
    const withSelection = await openSection('Edit');
    fireEvent.click(within(withSelection).getByRole('menuitem', { name: 'Save selection as snippet' }));
    expect(commands.services.saveSnippet).toHaveBeenCalledOnce();

    const view = await openSection('View');
    const minimap = within(view).getByRole('menuitemcheckbox', { name: 'Minimap' });
    expect(minimap).toHaveAttribute('aria-checked', 'true');
    fireEvent.click(minimap);
    expect(commands.services.toggleSetting).toHaveBeenCalledExactlyOnceWith('bionodulo.showMinimap');
  });

  it('skips a command that is not registered or is hidden here, with its separator', async () => {
    render(<AppMenu />);
    let file = await openSection('File');
    // workflow.saveCopy and tabs.reopenClosed are not registered yet, and the
    // workflow picker belongs to the cloud editor: the groups are shorter and
    // no separator is doubled.
    expect(rowNames(file)).toEqual([
      'New workflow tab', 'Import workflow', 'Export workflow', SEPARATOR,
      'Duplicate current workflow tab', 'Close current workflow tab', SEPARATOR,
      'Suggest workflow name', 'Copy share URL', SEPARATOR,
      'Settings',
    ]);
    const run = await openSection('Run');
    expect(within(run).getByRole('menuitem', { name: 'Run selected nodes' })).toBeInTheDocument();
    expect(within(run).getByRole('menuitem', { name: 'Run on cloud' })).toBeInTheDocument();
    fireEvent.keyDown(document, { key: 'Tab' });

    // The cloud editor has no local host: its commands leave the menu.
    act(() => commands.setContext({ editorMode: true }));
    const cloudRun = await openSection('Run');
    expect(rowNames(cloudRun)).toEqual([
      'Run workflow', 'Stop run', 'Batch from sample sheet...', SEPARATOR, 'Run workflow doctor', 'Clear console logs',
    ]);
    const view = await openSection('View');
    expect(within(view).queryByRole('menuitem', { name: 'Open environment' })).not.toBeInTheDocument();
    expect(within(view).getByRole('menuitem', { name: 'Open nodes' })).toBeInTheDocument();
    fireEvent.keyDown(document, { key: 'Tab' });

    // A command registered later takes its place without a change to the menu.
    const dispose = registerCommands([{
      id: 'workflow.saveCopy', titleKey: 'common.save', group: COMMAND_GROUPS.Workflow, run: () => undefined,
    }]);
    try {
      file = await openSection('File');
      // The cloud editor also offers the picker of the account's workflows.
      expect(rowNames(file).slice(0, 6)).toEqual([
        'New workflow tab', 'Open workflow...', 'Import workflow', 'Export workflow', 'Save', SEPARATOR,
      ]);
    } finally {
      act(() => dispose());
    }
  });

  it('disables a row whose command cannot run now', async () => {
    render(<AppMenu />);
    const edit = await openSection('Edit');
    // Nothing is selected and no run is going.
    expect(within(edit).getByRole('menuitem', { name: 'Copy' })).toBeDisabled();
    expect(within(edit).getByRole('menuitem', { name: 'Select all' })).toBeEnabled();
    const run = await openSection('Run');
    expect(within(run).getByRole('menuitem', { name: 'Stop run' })).toBeDisabled();
    expect(within(run).getByRole('menuitem', { name: 'Run workflow' })).toBeEnabled();
  });

  it('lists the palettes under View > Theme and stays open while they are tried', async () => {
    render(<AppMenu />);
    const view = await openSection('View');
    const themeRow = within(view).getByRole('menuitem', { name: 'Theme' });
    themeRow.focus();
    fireEvent.keyDown(themeRow, { key: 'ArrowRight' });
    await flushFrames();
    const theme = screen.getByRole('menu', { name: 'Theme' });
    const dark = within(theme).getByRole('menuitemradio', { name: 'Dark' });
    expect(within(theme).getByRole('menuitemradio', { name: 'Light' })).toBeInTheDocument();

    fireEvent.click(dark);
    expect(getActivePaletteId()).toBe('dark');
    expect(screen.getByRole('menu', { name: 'Theme' })).toBeInTheDocument();
    expect(within(screen.getByRole('menu', { name: 'Theme' })).getByRole('menuitemradio', { name: 'Dark' }))
      .toHaveAttribute('aria-checked', 'true');

    fireEvent.click(within(screen.getByRole('menu', { name: 'Theme' })).getByRole('menuitemradio', { name: 'Clinical' }));
    expect(getActivePaletteId()).toBe('clinical');
    expect(within(screen.getByRole('menu', { name: 'Theme' })).getByRole('menuitemradio', { name: 'Dark' }))
      .toHaveAttribute('aria-checked', 'false');
  });

  it('takes focus on F10 and on Alt alone, not on Alt with a key or a drag', () => {
    render(<><AppMenu /><button type="button">Elsewhere</button></>);
    const elsewhere = screen.getByRole('button', { name: 'Elsewhere' });
    const button = menuButton();

    elsewhere.focus();
    fireEvent.keyDown(elsewhere, { key: 'F10' });
    expect(button).toHaveFocus();

    elsewhere.focus();
    fireEvent.keyDown(elsewhere, { key: 'Alt', altKey: true });
    fireEvent.keyUp(elsewhere, { key: 'Alt' });
    expect(button).toHaveFocus();

    // Alt+C collapses nodes, Alt+drag clones them: neither is a press of Alt alone.
    elsewhere.focus();
    fireEvent.keyDown(elsewhere, { key: 'Alt', altKey: true });
    fireEvent.keyDown(elsewhere, { key: 'c', altKey: true });
    fireEvent.keyUp(elsewhere, { key: 'c', altKey: true });
    fireEvent.keyUp(elsewhere, { key: 'Alt' });
    expect(elsewhere).toHaveFocus();

    fireEvent.keyDown(elsewhere, { key: 'Alt', altKey: true });
    fireEvent.pointerDown(elsewhere);
    fireEvent.keyUp(elsewhere, { key: 'Alt' });
    expect(elsewhere).toHaveFocus();

    // The button opens with the arrow key, on its first menu.
    button.focus();
    fireEvent.keyDown(button, { key: 'ArrowDown' });
    expect(screen.getByRole('menuitem', { name: 'File' })).toHaveFocus();
  });
});
