import { useSyncExternalStore } from 'react';
import type { TFunction } from 'i18next';
import type { CommandGroup } from '../state/commandPalette';
import { logError } from '../state/logging';
import { notifyCodeLoadFailure } from '../utils/codeLoadNotice';
import { getCommandContext, type CommandContext } from './context';

/**
 * Where a key binding may fire.
 * - 'global' (default) and 'canvas': not while a modal or popover is open.
 * - 'modal': only while one is open.
 */
export type CommandScope = 'global' | 'canvas' | 'modal';

/**
 * One user action. The palette, key bindings, the shortcuts editor and buttons
 * all read the same definition, so a title, a shortcut or a visibility rule is
 * stated once.
 */
export interface Command {
  id: string;
  titleKey: string;
  /** Interpolation values for `titleKey`. */
  titleValues?(t: TFunction): Record<string, unknown>;
  descriptionKey?: string;
  /** A description computed from data; wins over `descriptionKey` when it returns text. */
  description?(ctx: CommandContext, t: TFunction): string | undefined;
  group: CommandGroup;
  /** An `Icon` name. */
  icon?: string;
  /** Extra words the palette search matches. */
  keywords?: string[];
  /** `Mod` is Cmd on Apple platforms and Ctrl elsewhere. */
  defaultBinding?: string;
  /** Further default bindings, listed after the first. */
  altBindings?: string[];
  scope?: CommandScope;
  /**
   * Let the binding fire while a text field has focus: in every field, or in
   * the fields this function accepts.
   */
  allowInInputs?: boolean | ((field: HTMLElement) => boolean);
  /** False runs the command once per key press instead of on every auto-repeat. */
  allowRepeat?: boolean;
  /**
   * The browser's own copy, cut or paste happens on this command's keys: the
   * key press is left to it, and the command runs from the clipboard event it
   * fires, with `{ clipboardEvent }` as arguments. That event carries the
   * clipboard without a permission prompt and keeps pasted files flowing to
   * other paste handlers.
   */
  clipboardEvent?: 'copy' | 'cut' | 'paste';
  /** False keeps the command out of the palette; it stays bindable. */
  palette?: boolean;
  /**
   * False for a command that acts on a target only a menu or a button can
   * pass in (a node, a link, a point): it gets no key binding and the
   * shortcuts editor leaves it out.
   */
  bindable?: boolean;
  /** False hides the command everywhere and makes its bindings inert. */
  when?(ctx: CommandContext): boolean;
  enabled?(ctx: CommandContext): boolean;
  checked?(ctx: CommandContext): boolean;
  /** What it resolves to reaches a caller of executeCommandForResult (workflow.run: the runs it started). */
  run(ctx: CommandContext, args?: unknown): void | Promise<unknown>;
}

const commands = new Map<string, Command>();
const listeners = new Set<() => void>();
let snapshot: readonly Command[] = [];

function emit(): void {
  snapshot = Array.from(commands.values());
  listeners.forEach(listener => listener());
}

/**
 * Add commands; the returned function removes them again. An id can be
 * registered once: a second definition would make the palette row, the binding
 * and the button disagree about what the action is.
 */
export function registerCommands(next: readonly Command[]): () => void {
  const seen = new Set<string>();
  for (const command of next) {
    if (commands.has(command.id) || seen.has(command.id)) {
      throw new Error(`Command "${command.id}" is already registered`);
    }
    seen.add(command.id);
  }
  next.forEach(command => commands.set(command.id, command));
  emit();
  return () => {
    let removed = false;
    for (const command of next) {
      if (commands.get(command.id) === command) {
        commands.delete(command.id);
        removed = true;
      }
    }
    if (removed) emit();
  };
}

export function getCommand(id: string): Command | undefined {
  return commands.get(id);
}

/** Every registered command, in registration order. Stable until the set changes. */
export function listCommands(): readonly Command[] {
  return snapshot;
}

export function subscribeCommands(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function useCommands(): readonly Command[] {
  return useSyncExternalStore(subscribeCommands, listCommands, listCommands);
}

/** Hidden when there is no context yet: nothing can run without the shell. */
export function isCommandVisible(command: Command, ctx: CommandContext | null): ctx is CommandContext {
  return ctx !== null && (command.when ? command.when(ctx) : true);
}

export function isCommandEnabled(command: Command, ctx: CommandContext): boolean {
  return command.enabled ? command.enabled(ctx) : true;
}

export function isCommandChecked(command: Command, ctx: CommandContext): boolean {
  return command.checked ? command.checked(ctx) : false;
}

export function commandTitle(command: Command, t: TFunction): string {
  return t(command.titleKey, command.titleValues?.(t) ?? {});
}

export function commandDescription(command: Command, t: TFunction, ctx: CommandContext | null): string | undefined {
  const computed = ctx ? command.description?.(ctx, t) : undefined;
  if (computed) return computed;
  return command.descriptionKey ? t(command.descriptionKey) : undefined;
}

/**
 * Run a command by id. Resolves false when it did not run: unknown id, hidden
 * by `when`, disabled, or it threw. `run` is entered synchronously, so a
 * command may still use APIs that need the user gesture (clipboard, popups).
 */
export async function executeCommand(id: string, args?: unknown): Promise<boolean> {
  return (await executeCommandForResult(id, args)).ran;
}

/** executeCommand, also handing back what the command's run resolved to when it ran. */
export async function executeCommandForResult(id: string, args?: unknown): Promise<{ ran: boolean; result?: unknown }> {
  const command = commands.get(id);
  const ctx = getCommandContext();
  if (!command || !isCommandVisible(command, ctx) || !isCommandEnabled(command, ctx)) return { ran: false };
  try {
    return { ran: true, result: await command.run(ctx, args) };
  } catch (err) {
    logError(`command.${id}`, err);
    notifyCodeLoadFailure(err);
    return { ran: false };
  }
}
