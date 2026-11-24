import type { KeyboardEvent as ReactKeyboardEvent } from 'react';
import i18n from '../i18n';
import { listCommands, subscribeCommands, type Command, type CommandScope } from '../commands/registry';

export type KeybindingScope = CommandScope;

/** The bindings in effect for one command. */
export interface KeybindingRecord {
  /** The command id. */
  id: string;
  scope: KeybindingScope;
  /** The command's first default binding on this platform; '' when it has none. */
  defaultBinding: string;
  /** The first binding in effect; '' when unassigned. */
  binding: string;
  /** Every binding in effect: the user's choice, or else the defaults. */
  bindings: string[];
}

export interface KeybindingConflict {
  binding: string;
  actionIds: string[];
}

const STORAGE_KEY = 'bionodulo.keybindings.v1';
const listeners = new Set<() => void>();

let overrides = loadOverrides();
let snapshot = buildSnapshot();
// The table is derived from the registered commands, so it follows them.
subscribeCommands(emit);

function loadOverrides(): Record<string, string> {
  if (typeof localStorage === 'undefined') return {};
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    const parsed: unknown = raw ? JSON.parse(raw) : {};
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return {};
    const result: Record<string, string> = {};
    for (const [id, binding] of Object.entries(parsed)) {
      if (typeof binding === 'string') result[id] = binding;
    }
    return result;
  } catch {
    return {};
  }
}

function saveOverrides() {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(overrides));
  } catch {
    /* ignore */
  }
}

function defaultBindings(command: Command): string[] {
  const bindings: string[] = [];
  for (const raw of [command.defaultBinding, ...(command.altBindings ?? [])]) {
    const normalized = normalizeKeybinding(raw);
    if (normalized && !bindings.includes(normalized)) bindings.push(normalized);
  }
  return bindings;
}

// A stored entry for an id no command has is left alone: it is neither shown
// nor matched, and it is still there if that command registers later.
function buildSnapshot(): KeybindingRecord[] {
  return listCommands().filter(command => command.bindable !== false).map(command => {
    const defaults = defaultBindings(command);
    let bindings = defaults;
    if (Object.prototype.hasOwnProperty.call(overrides, command.id)) {
      const override = normalizeKeybinding(overrides[command.id]);
      bindings = override ? [override] : [];
    }
    return {
      id: command.id,
      scope: command.scope ?? 'global',
      defaultBinding: defaults[0] ?? '',
      binding: bindings[0] ?? '',
      bindings,
    };
  });
}

function emit() {
  snapshot = buildSnapshot();
  listeners.forEach(listener => listener());
}

/** Shortcuts use Cmd on Apple platforms and Ctrl everywhere else. */
export function isApplePlatform(): boolean {
  return typeof navigator !== 'undefined' && /Macintosh|Mac OS X|iPhone|iPad|iPod/.test(navigator.userAgent);
}

function normalizeKeyName(key: string): string {
  const aliases: Record<string, string> = {
    esc: 'Escape',
    escape: 'Escape',
    del: 'Delete',
    delete: 'Delete',
    backspace: 'Backspace',
    enter: 'Enter',
    return: 'Enter',
    space: 'Space',
    ' ': 'Space',
    tab: 'Tab',
    up: 'ArrowUp',
    down: 'ArrowDown',
    left: 'ArrowLeft',
    right: 'ArrowRight',
    comma: ',',
    period: '.',
    slash: '/',
    backslash: '\\',
    grave: '`',
  };
  const trimmed = key.trim();
  const alias = aliases[trimmed.toLowerCase()];
  if (alias) return alias;
  if (/^arrow(up|down|left|right)$/i.test(trimmed)) {
    return `Arrow${trimmed.slice(5, 6).toUpperCase()}${trimmed.slice(6).toLowerCase()}`;
  }
  if (trimmed.length === 1) return trimmed.toUpperCase();
  return trimmed.slice(0, 1).toUpperCase() + trimmed.slice(1);
}

/**
 * The stored form of a binding: concrete modifiers in a fixed order, then the
 * key. `Mod` resolves to the platform's primary modifier here, so everything
 * downstream (matching, conflicts, storage) deals in real keys only.
 */
export function normalizeKeybinding(binding: string | null | undefined): string | null {
  if (!binding) return null;
  const rawParts = binding.split('+').map(part => part.trim()).filter(Boolean);
  if (!rawParts.length) return null;

  const modifiers = new Set<string>();
  let key = '';
  rawParts.forEach(part => {
    const normalized = part.toLowerCase();
    if (normalized === 'mod') modifiers.add(isApplePlatform() ? 'Meta' : 'Ctrl');
    else if (normalized === 'ctrl' || normalized === 'control') modifiers.add('Ctrl');
    else if (normalized === 'cmd' || normalized === 'command' || normalized === 'meta') modifiers.add('Meta');
    else if (normalized === 'alt' || normalized === 'option') modifiers.add('Alt');
    else if (normalized === 'shift') modifiers.add('Shift');
    else key = normalizeKeyName(part);
  });

  if (!key) return null;
  const ordered = ['Ctrl', 'Meta', 'Alt', 'Shift'].filter(modifier => modifiers.has(modifier));
  return [...ordered, key].join('+');
}

const APPLE_MODIFIER_SYMBOLS: [string, string][] = [['Ctrl', '⌃'], ['Alt', '⌥'], ['Shift', '⇧'], ['Meta', '⌘']];

// The key names a keycap spells out; the stored binding keeps the English name.
const KEYCAP_WORDS = new Set(['Delete', 'Backspace', 'Enter', 'Space', 'Escape']);

function keycapWord(part: string): string {
  return KEYCAP_WORDS.has(part) ? i18n.t(`keyNames.${part}`) : part;
}

/** A binding as key caps for display: `Ctrl`, `Shift`, `Z` or, on Apple platforms, `⇧`, `⌘`, `Z`. */
export function keybindingParts(binding: string): string[] {
  const parts = binding.split('+').filter(Boolean);
  if (!isApplePlatform() || parts.length === 0) {
    return parts.map(keycapWord);
  }
  const modifiers = parts.slice(0, -1);
  return [
    ...APPLE_MODIFIER_SYMBOLS.filter(([name]) => modifiers.includes(name)).map(([, symbol]) => symbol),
    keycapWord(parts[parts.length - 1]),
  ];
}

/** A binding as one label: `Ctrl+Shift+Z` or, on Apple platforms, `⇧⌘Z`. */
export function formatKeybinding(binding: string): string {
  return keybindingParts(binding).join(isApplePlatform() ? '' : '+');
}

// With Shift held, `event.key` reports the shifted character ('?' for the '/'
// key on US layouts, '!' for '1'), so a binding written as 'Ctrl+Shift+/' or
// 'Shift+1' could never match. For punctuation and digit keys the physical key
// (`event.code`) names the character the binding means.
const PUNCTUATION_CODES: Record<string, string> = {
  Digit0: '0',
  Digit1: '1',
  Digit2: '2',
  Digit3: '3',
  Digit4: '4',
  Digit5: '5',
  Digit6: '6',
  Digit7: '7',
  Digit8: '8',
  Digit9: '9',
  Slash: '/',
  Backslash: '\\',
  Period: '.',
  Comma: ',',
  Semicolon: ';',
  Quote: "'",
  Backquote: '`',
  BracketLeft: '[',
  BracketRight: ']',
  Minus: '-',
  Equal: '=',
};

function bindingFromParts(event: KeyboardEvent | ReactKeyboardEvent, key: string): string {
  const parts: string[] = [];
  if (event.ctrlKey) parts.push('Ctrl');
  if (event.metaKey) parts.push('Meta');
  if (event.altKey) parts.push('Alt');
  if (event.shiftKey) parts.push('Shift');
  parts.push(normalizeKeyName(key));
  return parts.join('+');
}

function isModifierKey(key: string): boolean {
  return key === 'Control' || key === 'Shift' || key === 'Alt' || key === 'Meta';
}

// With Option held, macOS types another character for a letter ('ç' for C), so
// an Alt+letter binding names the physical letter key there.
function optionLetter(event: KeyboardEvent | ReactKeyboardEvent): string | undefined {
  if (!event.altKey || /^[a-z0-9]$/i.test(event.key)) return undefined;
  return /^Key([A-Z])$/.exec(event.code)?.[1];
}

export function eventToKeybinding(event: KeyboardEvent | ReactKeyboardEvent): string | null {
  const key = event.key;
  if (isModifierKey(key)) return null;
  const physical = (event.shiftKey ? PUNCTUATION_CODES[event.code] : undefined) ?? optionLetter(event);
  return bindingFromParts(event, physical ?? key);
}

/**
 * Every binding an event can stand for: the physical-key form first, then the
 * typed-character form, so bindings recorded before the physical key was used
 * (for example 'Ctrl+Shift+?') keep working.
 */
export function eventKeybindingForms(event: KeyboardEvent | ReactKeyboardEvent): string[] {
  const physical = eventToKeybinding(event);
  if (!physical) return [];
  const character = bindingFromParts(event, event.key);
  return physical === character ? [physical] : [physical, character];
}

export function keybindingMatchesEvent(binding: string | null | undefined, event: KeyboardEvent | ReactKeyboardEvent): boolean {
  const normalized = normalizeKeybinding(binding);
  return normalized !== null && eventKeybindingForms(event).includes(normalized);
}

export function getKeybindingsSnapshot(): KeybindingRecord[] {
  return snapshot;
}

export function subscribeKeybindings(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** Rebind a command; an empty or unusable binding leaves it unassigned. */
export function setKeybinding(id: string, binding: string): void {
  overrides = { ...overrides, [id]: normalizeKeybinding(binding) ?? '' };
  saveOverrides();
  emit();
}

export function resetKeybinding(id: string): void {
  const next = { ...overrides };
  delete next[id];
  overrides = next;
  saveOverrides();
  emit();
}

export function resetAllKeybindings(): void {
  overrides = {};
  saveOverrides();
  emit();
}

export function findKeybindingConflicts(bindings: KeybindingRecord[]): KeybindingConflict[] {
  const byBinding = new Map<string, string[]>();
  bindings.forEach(record => {
    record.bindings.forEach(binding => {
      const ids = byBinding.get(binding) ?? [];
      ids.push(record.id);
      byBinding.set(binding, ids);
    });
  });

  return Array.from(byBinding.entries())
    .filter(([, actionIds]) => actionIds.length > 1)
    .map(([binding, actionIds]) => ({ binding, actionIds }));
}
