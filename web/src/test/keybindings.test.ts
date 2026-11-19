import { afterEach, describe, expect, it, vi } from 'vitest';
import { APP_COMMANDS } from '../commands/definitions';
import { registerCommands, type Command } from '../commands/registry';
import { COMMAND_GROUPS } from '../state/commandPalette';
import {
  eventToKeybinding,
  findKeybindingConflicts,
  formatKeybinding,
  getKeybindingsSnapshot,
  keybindingMatchesEvent,
  keybindingParts,
  normalizeKeybinding,
  resetAllKeybindings,
  resetKeybinding,
  setKeybinding,
  subscribeKeybindings,
} from '../state/keybindings';

const STORAGE_KEY = 'bionodulo.keybindings.v1';
const MAC_USER_AGENT = 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Safari/605.1.15';

const shortcutsBinding = normalizeKeybinding(APP_COMMANDS.find(command => command.id === 'shortcuts.open')!.defaultBinding)!;

function command(id: string, extra: Partial<Command> = {}): Command {
  return { id, titleKey: 'common.close', group: COMMAND_GROUPS.Tools, run: () => undefined, ...extra };
}

function record(id: string) {
  return getKeybindingsSnapshot().find(candidate => candidate.id === id);
}

const disposers: Array<() => void> = [];
function register(...commands: Command[]) {
  disposers.push(registerCommands(commands));
}

afterEach(() => {
  disposers.splice(0).forEach(dispose => dispose());
  resetAllKeybindings();
  vi.unstubAllGlobals();
});

describe('keybinding matching', () => {
  it('fires the default Ctrl+Shift+/ binding for the shifted "?" character', () => {
    const event = new KeyboardEvent('keydown', { key: '?', code: 'Slash', shiftKey: true, ctrlKey: true });
    expect(shortcutsBinding).toBe('Ctrl+Shift+/');
    expect(keybindingMatchesEvent(shortcutsBinding, event)).toBe(true);
    expect(eventToKeybinding(event)).toBe('Ctrl+Shift+/');
  });

  it('keeps matching a binding recorded with the shifted character', () => {
    const event = new KeyboardEvent('keydown', { key: '?', code: 'Slash', shiftKey: true, ctrlKey: true });
    expect(keybindingMatchesEvent('Ctrl+Shift+?', event)).toBe(true);
  });

  it('does not treat the unshifted key as the shifted binding', () => {
    const event = new KeyboardEvent('keydown', { key: '/', code: 'Slash', ctrlKey: true });
    expect(keybindingMatchesEvent(shortcutsBinding, event)).toBe(false);
    expect(keybindingMatchesEvent('Ctrl+/', event)).toBe(true);
  });

  it('matches Shift+digit on the digit key, whatever character Shift gives it', () => {
    const event = new KeyboardEvent('keydown', { key: '!', code: 'Digit1', shiftKey: true });
    expect(eventToKeybinding(event)).toBe('Shift+1');
    expect(keybindingMatchesEvent('Shift+1', event)).toBe(true);
  });

  it('matches Alt+letter on the letter key when Option types another character (macOS)', () => {
    const option = new KeyboardEvent('keydown', { key: 'ç', code: 'KeyC', altKey: true });
    expect(eventToKeybinding(option)).toBe('Alt+C');
    expect(keybindingMatchesEvent('Alt+C', option)).toBe(true);
    // Elsewhere Alt leaves the letter, which stays the binding's key.
    const alt = new KeyboardEvent('keydown', { key: 'c', code: 'KeyC', altKey: true });
    expect(eventToKeybinding(alt)).toBe('Alt+C');
  });

  it('leaves letters and other keys on event.key', () => {
    const event = new KeyboardEvent('keydown', { key: 'A', code: 'KeyA', shiftKey: true, ctrlKey: true });
    expect(eventToKeybinding(event)).toBe('Ctrl+Shift+A');
    expect(keybindingMatchesEvent('Ctrl+Shift+A', event)).toBe(true);
    expect(eventToKeybinding(new KeyboardEvent('keydown', { key: 'Shift', code: 'ShiftLeft', shiftKey: true }))).toBeNull();
  });
});

describe('the binding table', () => {
  it('has one record per registered command, from its default bindings', () => {
    expect(getKeybindingsSnapshot()).toEqual([]);

    register(
      command('test.save', { defaultBinding: 'Mod+S', altBindings: ['Mod+Shift+S', 'ctrl+s'], scope: 'canvas' }),
      command('test.plain'),
    );

    expect(getKeybindingsSnapshot()).toEqual([
      { id: 'test.save', scope: 'canvas', defaultBinding: 'Ctrl+S', binding: 'Ctrl+S', bindings: ['Ctrl+S', 'Ctrl+Shift+S'] },
      { id: 'test.plain', scope: 'global', defaultBinding: '', binding: '', bindings: [] },
    ]);
  });

  it('follows the registry and tells subscribers', () => {
    const listener = vi.fn();
    const unsubscribe = subscribeKeybindings(listener);
    const dispose = registerCommands([command('test.temporary', { defaultBinding: 'Mod+J' })]);
    expect(record('test.temporary')?.binding).toBe('Ctrl+J');
    expect(listener).toHaveBeenCalledOnce();

    dispose();
    expect(record('test.temporary')).toBeUndefined();
    expect(listener).toHaveBeenCalledTimes(2);
    unsubscribe();
  });

  it('lets a rebinding replace every default, persists it under the same storage key and resets it', () => {
    register(command('test.save', { defaultBinding: 'Mod+S', altBindings: ['Mod+Shift+S'] }));

    setKeybinding('test.save', 'alt+shift+p');
    expect(record('test.save')).toMatchObject({ defaultBinding: 'Ctrl+S', binding: 'Alt+Shift+P', bindings: ['Alt+Shift+P'] });
    expect(JSON.parse(localStorage.getItem(STORAGE_KEY)!)).toEqual({ 'test.save': 'Alt+Shift+P' });

    setKeybinding('test.save', '');
    expect(record('test.save')).toMatchObject({ binding: '', bindings: [] });
    expect(JSON.parse(localStorage.getItem(STORAGE_KEY)!)).toEqual({ 'test.save': '' });

    resetKeybinding('test.save');
    expect(record('test.save')).toMatchObject({ binding: 'Ctrl+S', bindings: ['Ctrl+S', 'Ctrl+Shift+S'] });
    expect(JSON.parse(localStorage.getItem(STORAGE_KEY)!)).toEqual({});
  });

  it('keeps a rebinding of a command that is not registered yet', () => {
    setKeybinding('test.late', 'Ctrl+L');
    expect(record('test.late')).toBeUndefined();

    register(command('test.late', { defaultBinding: 'Mod+K' }));

    expect(record('test.late')).toMatchObject({ defaultBinding: 'Ctrl+K', binding: 'Ctrl+L' });
  });

  it('reports commands that share a binding', () => {
    register(
      command('test.one', { defaultBinding: 'Mod+J' }),
      command('test.two', { defaultBinding: 'Mod+J' }),
      command('test.three', { defaultBinding: 'Mod+U' }),
    );

    expect(findKeybindingConflicts(getKeybindingsSnapshot())).toEqual([
      { binding: 'Ctrl+J', actionIds: ['test.one', 'test.two'] },
    ]);
  });

  it('resolves Mod to Cmd and writes key caps the Apple way on a Mac', () => {
    vi.stubGlobal('navigator', { userAgent: MAC_USER_AGENT });

    register(command('test.save', { defaultBinding: 'Mod+Shift+S' }));

    expect(record('test.save')?.binding).toBe('Meta+Shift+S');
    expect(keybindingParts('Meta+Shift+S')).toEqual(['⇧', '⌘', 'S']);
    expect(formatKeybinding('Meta+Shift+S')).toBe('⇧⌘S');
    expect(normalizeKeybinding('Ctrl+S')).toBe('Ctrl+S');
  });
});
