import { describe, expect, it } from 'vitest';
import { DEFAULT_KEYBINDINGS, eventToKeybinding, keybindingMatchesEvent } from '../state/keybindings';

const shortcutsBinding = DEFAULT_KEYBINDINGS.find(binding => binding.id === 'shortcuts.open')!.defaultBinding;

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

  it('leaves letters and other keys on event.key', () => {
    const event = new KeyboardEvent('keydown', { key: 'A', code: 'KeyA', shiftKey: true, ctrlKey: true });
    expect(eventToKeybinding(event)).toBe('Ctrl+Shift+A');
    expect(keybindingMatchesEvent('Ctrl+Shift+A', event)).toBe(true);
    expect(eventToKeybinding(new KeyboardEvent('keydown', { key: 'Shift', code: 'ShiftLeft', shiftKey: true }))).toBeNull();
  });
});
