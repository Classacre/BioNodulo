import { createElement } from 'react';
import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { CommandButton } from '../commands/CommandButton';
import { getCommandContext, type CommandContext } from '../commands/context';
import { APP_COMMANDS } from '../commands/definitions';
import {
  executeCommand,
  getCommand,
  isCommandVisible,
  listCommands,
  registerCommands,
  subscribeCommands,
  type Command,
} from '../commands/registry';
import i18n from '../i18n';
import { COMMAND_GROUPS } from '../state/commandPalette';
import { findKeybindingConflicts, getKeybindingsSnapshot, setKeybinding } from '../state/keybindings';
import { installTestCommands, type TestCommands, type TestContext } from './helpers/commands';

const loggingMock = vi.hoisted(() => ({ logError: vi.fn() }));

const desktop = vi.hoisted(() => ({ value: false }));
vi.mock('../desktop/host', async importOriginal => ({
  ...(await importOriginal<typeof import('../desktop/host')>()),
  isDesktop: () => desktop.value,
}));
vi.mock('../state/logging', async importOriginal => ({
  ...(await importOriginal<typeof import('../state/logging')>()),
  logError: loggingMock.logError,
}));

function command(id: string, extra: Partial<Command> = {}): Command {
  return { id, titleKey: 'common.close', group: COMMAND_GROUPS.Tools, run: vi.fn(), ...extra };
}

describe('commands', () => {
  let commands: TestCommands | undefined;
  const disposers: Array<() => void> = [];

  function register(...next: Command[]) {
    disposers.push(registerCommands(next));
  }

  function install(context: TestContext = {}): TestCommands {
    commands = installTestCommands(context);
    return commands;
  }

  afterEach(() => {
    disposers.splice(0).forEach(dispose => dispose());
    commands?.dispose();
    commands = undefined;
    loggingMock.logError.mockReset();
  });

  describe('the registry', () => {
    it('registers an id once', () => {
      const first = command('test.once');
      register(first);

      expect(() => registerCommands([command('test.once')])).toThrow('Command "test.once" is already registered');
      expect(getCommand('test.once')).toBe(first);
    });

    it('registers none of a batch that repeats an id', () => {
      const before = listCommands();

      expect(() => registerCommands([command('test.a'), command('test.b'), command('test.a')]))
        .toThrow('Command "test.a" is already registered');

      expect(listCommands()).toBe(before);
      expect(getCommand('test.a')).toBeUndefined();
      expect(getCommand('test.b')).toBeUndefined();
    });

    it('lists commands in registration order and tells subscribers when the set changes', () => {
      const listener = vi.fn();
      const unsubscribe = subscribeCommands(listener);
      const one = command('test.one');
      const two = command('test.two');

      const removeOne = registerCommands([one]);
      const removeTwo = registerCommands([two]);
      const listed = listCommands();

      expect(listed).toEqual([one, two]);
      expect(listCommands()).toBe(listed);
      expect(listener).toHaveBeenCalledTimes(2);

      removeOne();
      expect(listCommands()).toEqual([two]);
      expect(listener).toHaveBeenCalledTimes(3);

      // Removing twice changes nothing and tells nobody.
      removeOne();
      expect(listener).toHaveBeenCalledTimes(3);

      removeTwo();
      expect(listCommands()).toEqual([]);
      unsubscribe();
    });

    it('leaves a later command with the same id alone when an old registration is removed', () => {
      const removeOld = registerCommands([command('test.reused')]);
      removeOld();
      const current = command('test.reused');
      register(current);

      removeOld();

      expect(getCommand('test.reused')).toBe(current);
    });
  });

  describe('executeCommand', () => {
    it('runs the command with the published context and the arguments', async () => {
      install();
      const run = vi.fn();
      register(command('test.run', { run }));

      const done = executeCommand('test.run', { sample: 3 });

      // Entered before anything is awaited, so the user gesture is still live.
      expect(run).toHaveBeenCalledExactlyOnceWith(getCommandContext(), { sample: 3 });
      await expect(done).resolves.toBe(true);
    });

    it('resolves once an asynchronous command has finished', async () => {
      install();
      let finish: () => void = () => undefined;
      const settled = vi.fn();
      register(command('test.slow', { run: () => new Promise<void>(resolve => { finish = resolve; }) }));

      const done = executeCommand('test.slow').then(settled);
      await Promise.resolve();
      expect(settled).not.toHaveBeenCalled();

      finish();
      await done;
      expect(settled).toHaveBeenCalledExactlyOnceWith(true);
    });

    it('does not run a command that is unknown, hidden or disabled', async () => {
      install();
      const hidden = command('test.hidden', { when: () => false });
      const disabled = command('test.disabled', { enabled: () => false });
      register(hidden, disabled);

      await expect(executeCommand('test.missing')).resolves.toBe(false);
      await expect(executeCommand('test.hidden')).resolves.toBe(false);
      await expect(executeCommand('test.disabled')).resolves.toBe(false);

      expect(hidden.run).not.toHaveBeenCalled();
      expect(disabled.run).not.toHaveBeenCalled();
    });

    it('asks when and enabled about the context of the moment', async () => {
      const installed = install();
      const gated = command('test.gated', {
        when: (ctx: CommandContext) => ctx.signedIn,
        enabled: (ctx: CommandContext) => ctx.hasSelection,
      });
      register(gated);

      await expect(executeCommand('test.gated')).resolves.toBe(false);

      installed.setContext({ signedIn: true });
      await expect(executeCommand('test.gated')).resolves.toBe(false);

      installed.setContext({ hasSelection: true });
      await expect(executeCommand('test.gated')).resolves.toBe(true);
      expect(gated.run).toHaveBeenCalledOnce();
    });

    it('runs nothing before the shell has published a context', async () => {
      const early = command('test.early');
      register(early);

      expect(isCommandVisible(early, getCommandContext())).toBe(false);
      await expect(executeCommand('test.early')).resolves.toBe(false);
      expect(early.run).not.toHaveBeenCalled();
    });

    it('reports a command that throws or rejects as not run, and logs it', async () => {
      install();
      const thrown = new Error('sync failure');
      const rejected = new Error('async failure');
      register(
        command('test.throws', { run: () => { throw thrown; } }),
        command('test.rejects', { run: () => Promise.reject(rejected) }),
      );

      await expect(executeCommand('test.throws')).resolves.toBe(false);
      await expect(executeCommand('test.rejects')).resolves.toBe(false);

      expect(loggingMock.logError.mock.calls).toEqual([
        ['command.test.throws', thrown],
        ['command.test.rejects', rejected],
      ]);
    });
  });

  describe('the built-in commands', () => {
    // What users may have rebound in stored settings: the id is the storage key.
    const REBINDABLE_BEFORE: Array<[id: string, binding: string, scope: 'global' | 'canvas']> = [
      ['commandPalette.open', 'Ctrl+K', 'global'],
      ['shortcuts.open', 'Ctrl+Shift+/', 'global'],
      ['view.focusMode', 'Ctrl+.', 'global'],
      ['nodes.search', 'Ctrl+F', 'global'],
      ['workflow.export', 'Ctrl+E', 'global'],
      ['workflow.import', 'Ctrl+I', 'global'],
      ['settings.toggle', 'Ctrl+,', 'global'],
      ['console.toggle', 'Ctrl+`', 'global'],
      ['ai.open', 'Ctrl+Shift+A', 'global'],
      ['rail.workspace', 'Ctrl+1', 'global'],
      ['rail.nodes', 'Ctrl+2', 'global'],
      ['rail.templates', 'Ctrl+3', 'global'],
      ['rail.environment', 'Ctrl+4', 'global'],
      ['rail.help', 'Ctrl+6', 'global'],
      ['rail.console', 'Ctrl+7', 'global'],
      ['canvas.undo', 'Ctrl+Z', 'canvas'],
      ['canvas.redo', 'Ctrl+Y', 'canvas'],
      ['canvas.redoAlternate', 'Ctrl+Shift+Z', 'canvas'],
      ['canvas.group', 'Ctrl+G', 'canvas'],
    ];

    it('register together, each id once', () => {
      install();

      const ids = listCommands().map(candidate => candidate.id);
      expect(new Set(ids).size).toBe(ids.length);
      expect(ids).toEqual(expect.arrayContaining(APP_COMMANDS.map(candidate => candidate.id)));
    });

    it('have a title, and a description where one is named, in the base locale', () => {
      install();

      const missing = listCommands().flatMap(candidate => [candidate.titleKey, candidate.descriptionKey])
        .filter((key): key is string => Boolean(key))
        .filter(key => !i18n.exists(key));
      expect(missing).toEqual([]);
    });

    it('keep the id, default binding and scope of every shortcut that could already be rebound', () => {
      install();
      const records = new Map(getKeybindingsSnapshot().map(record => [record.id, record]));

      for (const [id, binding, scope] of REBINDABLE_BEFORE) {
        expect(records.get(id), id).toMatchObject({ defaultBinding: binding, binding, scope });
      }
    });

    it('run on Ctrl+Enter, stop on Ctrl+Alt+Enter and toggle the runs panel on Ctrl+Shift+`', () => {
      install();
      const records = new Map(getKeybindingsSnapshot().map(record => [record.id, record]));

      // Ctrl+R reloads a browser tab, so the browser editor no longer claims it.
      expect(records.get('workflow.run')).toMatchObject({ defaultBinding: 'Ctrl+Enter', bindings: ['Ctrl+Enter'] });
      expect(records.get('run.stop')).toMatchObject({ defaultBinding: 'Ctrl+Alt+Enter', scope: 'global' });
      expect(records.get('runs.toggle')).toMatchObject({ defaultBinding: 'Ctrl+Shift+`' });
    });

    it('keep Ctrl+R for Run in the desktop app, unless the person rebound Run', () => {
      desktop.value = true;
      try {
        install();
        const run = () => getKeybindingsSnapshot().find(record => record.id === 'workflow.run');
        expect(run()).toMatchObject({ defaultBinding: 'Ctrl+Enter', bindings: ['Ctrl+Enter', 'Ctrl+R'] });

        act(() => setKeybinding('workflow.run', 'Alt+R'));
        expect(run()?.bindings).toEqual(['Alt+R']);
      } finally {
        desktop.value = false;
      }
    });

    it('ship without two commands on one key', () => {
      install();

      expect(findKeybindingConflicts(getKeybindingsSnapshot())).toEqual([]);
    });

    it('include opening an existing workflow, where there are workflows to pick from', async () => {
      const installed = install();

      expect(getCommand('workflow.open')?.palette).not.toBe(false);
      // The picker lists the account's cloud workflows; a local host has none.
      await expect(executeCommand('workflow.open')).resolves.toBe(false);
      expect(installed.services.openDialog).not.toHaveBeenCalled();

      installed.setContext({ editorMode: true });
      await expect(executeCommand('workflow.open')).resolves.toBe(true);
      expect(installed.services.openDialog).toHaveBeenCalledExactlyOnceWith('openWorkflow');
    });

    it('have no HPC panel command', () => {
      install();

      expect(getCommand('rail.hpc')).toBeUndefined();
    });

    it('send both console commands to the console and the runs command to the runs drawer', async () => {
      const { services } = install();

      await executeCommand('console.toggle');
      await executeCommand('rail.console');
      expect(services.toggleConsole).toHaveBeenCalledTimes(2);
      expect(services.toggleRunsDrawer).not.toHaveBeenCalled();

      await executeCommand('runs.toggle');
      expect(services.toggleRunsDrawer).toHaveBeenCalledOnce();
      expect(services.toggleConsole).toHaveBeenCalledTimes(2);
    });

    it.each([
      'workflow.runSelected',
      'rail.environment',
      'rail.runtimeArtifacts',
      'cache.toggle',
      'cache.clear',
      'queue.clear',
    ])('hide %s, which needs a local host, in the cloud editor', async id => {
      const installed = install();
      const hostCommand = getCommand(id)!;
      expect(isCommandVisible(hostCommand, getCommandContext())).toBe(true);

      installed.setContext({ editorMode: true });

      expect(isCommandVisible(hostCommand, getCommandContext())).toBe(false);
      await expect(executeCommand(id)).resolves.toBe(false);
      for (const service of Object.values(installed.services)) expect(service).not.toHaveBeenCalled();
    });

    it('offer cloud compute only to a signed-in user', async () => {
      const installed = install();

      await expect(executeCommand('rail.compute')).resolves.toBe(false);

      installed.setContext({ signedIn: true });
      await expect(executeCommand('rail.compute')).resolves.toBe(true);
      expect(installed.services.togglePanel).toHaveBeenCalledExactlyOnceWith('compute');
    });
  });

  describe('CommandButton', () => {
    it('shows the command, names its binding and runs it with the arguments', () => {
      install();
      const run = vi.fn();
      register(command('test.button', { titleKey: 'common.save', defaultBinding: 'Mod+J', run }));

      render(createElement(CommandButton, { commandId: 'test.button', args: 'payload', className: 'btn' }));
      const button = screen.getByRole('button', { name: 'Save' });

      expect(button).toHaveAttribute('title', 'Save (Ctrl+J)');
      expect(button).toHaveClass('btn');

      act(() => setKeybinding('test.button', 'Alt+J'));
      expect(button).toHaveAttribute('title', 'Save (Alt+J)');

      act(() => setKeybinding('test.button', ''));
      expect(button).toHaveAttribute('title', 'Save');

      fireEvent.click(button);
      expect(run).toHaveBeenCalledExactlyOnceWith(getCommandContext(), 'payload');
    });

    it('is disabled with its command and gone when the command is hidden or unknown', () => {
      const installed = install();
      const gated = command('test.gated', {
        titleKey: 'common.save',
        when: (ctx: CommandContext) => !ctx.editorMode,
        enabled: (ctx: CommandContext) => ctx.signedIn,
      });
      register(gated);

      render(createElement(CommandButton, { commandId: 'test.gated' }));
      render(createElement(CommandButton, { commandId: 'test.unknown' }));

      expect(screen.getAllByRole('button')).toHaveLength(1);
      expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled();

      act(() => installed.setContext({ signedIn: true }));
      expect(screen.getByRole('button', { name: 'Save' })).toBeEnabled();

      act(() => installed.setContext({ editorMode: true }));
      expect(screen.queryByRole('button')).not.toBeInTheDocument();
    });
  });
});
