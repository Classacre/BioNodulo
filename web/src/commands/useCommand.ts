import { useCallback, useSyncExternalStore } from 'react';
import { useTranslation } from 'react-i18next';
import { formatKeybinding, getKeybindingsSnapshot, subscribeKeybindings } from '../state/keybindings';
import { useCommandContext } from './context';
import {
  commandDescription,
  commandTitle,
  executeCommand,
  isCommandChecked,
  isCommandEnabled,
  isCommandVisible,
  useCommands,
} from './registry';

export interface CommandState {
  title: string;
  description: string | undefined;
  /** The first binding in effect, written for this platform; undefined when unassigned. */
  shortcut: string | undefined;
  /** The same binding in the form aria-keyshortcuts takes (`Control+Shift+Z`). */
  ariaKeyShortcuts: string | undefined;
  visible: boolean;
  enabled: boolean;
  checked: boolean;
  /** Resolves false when the command did not run. */
  run(args?: unknown): Promise<boolean>;
}

/**
 * What a button or menu item needs to show and trigger one command. An id that
 * is not registered (yet) reads as hidden, so a control bound to it renders
 * nothing instead of a dead button.
 */
export function useCommand(id: string): CommandState {
  const { t } = useTranslation();
  const command = useCommands().find(candidate => candidate.id === id);
  const ctx = useCommandContext();
  const bindings = useSyncExternalStore(subscribeKeybindings, getKeybindingsSnapshot, getKeybindingsSnapshot);
  const run = useCallback((args?: unknown) => executeCommand(id, args), [id]);

  if (!command || !isCommandVisible(command, ctx)) {
    return {
      title: '', description: undefined, shortcut: undefined, ariaKeyShortcuts: undefined,
      visible: false, enabled: false, checked: false, run,
    };
  }
  const binding = bindings.find(record => record.id === id)?.binding;
  return {
    title: commandTitle(command, t),
    description: commandDescription(command, t, ctx),
    shortcut: binding ? formatKeybinding(binding) : undefined,
    ariaKeyShortcuts: binding ? binding.split('+').map(part => (part === 'Ctrl' ? 'Control' : part)).join('+') : undefined,
    visible: true,
    enabled: isCommandEnabled(command, ctx),
    checked: isCommandChecked(command, ctx),
    run,
  };
}
