import { act, render, screen } from '@testing-library/react';
import i18n from 'i18next';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { getCommandContext } from '../commands/context';
import { RECENTLY_CLOSED_PROVIDER } from '../commands/definitions/documents';
import { commandTitle, getCommand } from '../commands/registry';
import { CommandPaletteHost } from '../components/ui/CommandPalette';
import { loadNodeSearches } from '../features/nodeSearch/searchesOnFirstUse';
import type { ClosedTab } from '../features/workflow/closedTabs';
import { closeCommandPalette, openCommandPalette } from '../state/commandPalette';
import { getKeybindingsSnapshot } from '../state/keybindings';
import { installTestCommands, type TestCommands } from './helpers/commands';
import '../i18n';

const desktop = vi.hoisted(() => ({ value: false }));
vi.mock('../desktop/host', async importOriginal => ({
  ...(await importOriginal<typeof import('../desktop/host')>()),
  isDesktop: () => desktop.value,
}));

function press(init: KeyboardEventInit, target: EventTarget = document.body): KeyboardEvent {
  const event = new KeyboardEvent('keydown', { bubbles: true, cancelable: true, ...init });
  act(() => { target.dispatchEvent(event); });
  return event;
}

const SAVE = { key: 's', code: 'KeyS', ctrlKey: true };
const REOPEN = { key: 'T', code: 'KeyT', ctrlKey: true, shiftKey: true };

function closed(id: string, name: string, closedAt: number): ClosedTab {
  return { key: `${id}:${closedAt}`, id, name, index: 0, viewport: null, closedAt };
}

// The palette's body loads on first use.
beforeAll(() => loadNodeSearches());

let commands: TestCommands | undefined;
afterEach(() => {
  closeCommandPalette();
  commands?.dispose();
  commands = undefined;
  desktop.value = false;
});

describe('Ctrl+S', () => {
  it('saves the open tab: a copy on this computer, the row now in the cloud editor, also from a field', () => {
    commands = installTestCommands({ activeWorkflowId: 'wf-open' });
    const t = i18n.t.bind(i18n);
    expect(commandTitle(getCommand('workflow.saveCopy')!, t)).toBe('Save a copy…');
    const event = press(SAVE);
    // The browser's own "save page" is not opened.
    expect(event.defaultPrevented).toBe(true);
    expect(commands.services.saveCopy).toHaveBeenCalledExactlyOnceWith('wf-open');

    const field = document.createElement('input');
    document.body.appendChild(field);
    try {
      press(SAVE, field);
      expect(commands.services.saveCopy).toHaveBeenCalledTimes(2);
    } finally {
      field.remove();
    }

    commands.setContext({ editorMode: true });
    expect(getCommandContext()?.editorMode).toBe(true);
    expect(commandTitle(getCommand('workflow.saveCopy')!, t)).toBe('Save now');
  });

  it.each([
    ['a node', 'react-flow__node'],
    ['the Inspector', 'right-dock'],
  ])('from a field of %s, commits what is typed there before it saves', async (_where, holder) => {
    commands = installTestCommands({ activeWorkflowId: 'wf-open' });
    const order: string[] = [];
    commands.services.saveCopy.mockImplementation(() => { order.push('save'); });
    const host = document.createElement('div');
    host.className = holder;
    if (holder === 'right-dock') host.dataset.dock = 'inspector';
    const field = document.createElement('input');
    // A field hands its value to the workflow when it is left.
    field.addEventListener('blur', () => order.push('commit'));
    host.appendChild(field);
    document.body.appendChild(host);
    try {
      field.focus();
      press(SAVE, field);
      await act(async () => { await new Promise(resolve => setTimeout(resolve, 0)); });
      expect(order).toEqual(['commit', 'save']);
      expect(commands.services.saveCopy).toHaveBeenCalledExactlyOnceWith('wf-open');
    } finally {
      host.remove();
    }
  });

  it('saves the tab a menu names', async () => {
    commands = installTestCommands({ activeWorkflowId: 'wf-open' });
    await getCommand('workflow.saveCopy')!.run(getCommandContext()!, { id: 'wf-other' });
    expect(commands.services.saveCopy).toHaveBeenCalledExactlyOnceWith('wf-other');
  });
});

describe('reopening a closed tab', () => {
  it('is possible only when something was closed, and reopens the newest', async () => {
    commands = installTestCommands();
    const command = getCommand('tabs.reopenClosed')!;
    expect(command.enabled!(getCommandContext()!)).toBe(false);
    commands.services.closedTabs.mockReturnValue([closed('a', 'Alpha', 2), closed('b', 'Beta', 1)]);
    expect(command.enabled!(getCommandContext()!)).toBe(true);
    await command.run(getCommandContext()!);
    expect(commands.services.reopenClosedTab).toHaveBeenCalledExactlyOnceWith();
  });

  it('has Ctrl+Shift+T and Ctrl+W only in the desktop app, where no browser keeps them', () => {
    commands = installTestCommands();
    const bindings = (id: string) => getKeybindingsSnapshot().find(record => record.id === id)?.bindings ?? [];
    expect(bindings('tabs.reopenClosed')).toEqual([]);
    expect(bindings('workflow.closeTab')).toEqual([]);
    press(REOPEN);
    expect(commands.services.reopenClosedTab).not.toHaveBeenCalled();
    commands.dispose();

    desktop.value = true;
    commands = installTestCommands();
    commands.services.closedTabs.mockReturnValue([closed('a', 'Alpha', 2)]);
    expect(bindings('tabs.reopenClosed')).toEqual(['Ctrl+Shift+T']);
    expect(bindings('workflow.closeTab')).toEqual(['Ctrl+W']);
    press(REOPEN);
    expect(commands.services.reopenClosedTab).toHaveBeenCalledTimes(1);
    press({ key: 'w', code: 'KeyW', ctrlKey: true });
    expect(commands.services.closeActiveWorkflow).toHaveBeenCalledTimes(1);
  });

  it('lists every closed tab in the palette under "Recently closed", and reopens the chosen one', () => {
    commands = installTestCommands();
    const list = [closed('a', 'Alpha', Date.UTC(2026, 10, 25, 9)), closed('b', 'Beta', Date.UTC(2026, 10, 24, 9))];
    commands.services.closedTabs.mockReturnValue(list);
    const rows = RECENTLY_CLOSED_PROVIDER.search('', getCommandContext()!, i18n.t.bind(i18n));
    expect(rows.map(row => row.label)).toEqual(['Reopen: Alpha', 'Reopen: Beta']);
    expect(RECENTLY_CLOSED_PROVIDER.search('bet', getCommandContext()!, i18n.t.bind(i18n)).map(row => row.label)).toEqual(['Reopen: Beta']);

    // jsdom lays nothing out, so it has nothing to scroll.
    Element.prototype.scrollIntoView = vi.fn();
    render(<CommandPaletteHost />);
    act(() => openCommandPalette());
    act(() => { screen.getByRole('option', { name: /Reopen: Beta/ }).click(); });
    expect(commands.services.reopenClosedTab).toHaveBeenCalledExactlyOnceWith('b:' + list[1].closedAt);
  });
});
