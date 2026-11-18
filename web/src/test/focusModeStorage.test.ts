import { createStore } from 'jotai';
import { beforeEach, describe, expect, it } from 'vitest';
import { focusModeAtom, migrateLegacyFocusMode } from '../state/layoutAtoms';

describe('focus mode storage', () => {
  beforeEach(() => {
    localStorage.clear();
  });

  it('moves a legacy "1" preference to the current key and drops the legacy key', () => {
    localStorage.setItem('bionodulo.focusMode', '1');
    migrateLegacyFocusMode();
    expect(localStorage.getItem('bionodulo.focus_mode')).toBe('true');
    expect(localStorage.getItem('bionodulo.focusMode')).toBeNull();
  });

  it('moves a legacy "0" preference as false', () => {
    localStorage.setItem('bionodulo.focusMode', '0');
    migrateLegacyFocusMode();
    expect(localStorage.getItem('bionodulo.focus_mode')).toBe('false');
    expect(localStorage.getItem('bionodulo.focusMode')).toBeNull();
  });

  it('keeps a preference already stored under the current key', () => {
    localStorage.setItem('bionodulo.focus_mode', 'false');
    localStorage.setItem('bionodulo.focusMode', '1');
    migrateLegacyFocusMode();
    expect(localStorage.getItem('bionodulo.focus_mode')).toBe('false');
    expect(localStorage.getItem('bionodulo.focusMode')).toBeNull();
  });

  it('writes only the current key when focus mode changes', () => {
    const store = createStore();
    store.set(focusModeAtom, true);
    expect(localStorage.getItem('bionodulo.focus_mode')).toBe('true');
    expect(localStorage.getItem('bionodulo.focusMode')).toBeNull();
  });

  it('reads values written by earlier builds under the current key', () => {
    localStorage.setItem('bionodulo.focus_mode', 'true');
    const store = createStore();
    const unsubscribe = store.sub(focusModeAtom, () => {});
    expect(store.get(focusModeAtom)).toBe(true);
    unsubscribe();
  });
});
