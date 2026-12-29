import type { ReactNode } from 'react';
import { useSyncExternalStore } from 'react';

export type DialogTone = 'default' | 'danger' | 'warning' | 'success';
export type DialogKind = 'alert' | 'confirm' | 'prompt' | 'choice';

/** One button of a choice dialog; its value is what the dialog resolves to. */
export interface DialogChoice<T extends string = string> {
  value: T;
  label: string;
  /** The one primary button, which has the focus when the dialog opens (the first choice when none says so). */
  primary?: boolean;
  danger?: boolean;
}

export interface ChoiceDialogOptions<T extends string = string> {
  /** Plain text: it also names the dialog for assistive technology. */
  title: string;
  message: ReactNode;
  /**
   * In reading order, the primary one usually last as in a confirmation.
   * Escape and any other dismissal resolve to null.
   */
  choices: readonly DialogChoice<T>[];
}

export interface DialogOptions {
  /** Plain text: it also names the dialog for assistive technology. */
  title?: string;
  message: ReactNode;
  confirmLabel?: string;
  cancelLabel?: string;
  tone?: DialogTone;
}

export interface PromptDialogOptions extends DialogOptions {
  defaultValue?: string;
  inputLabel?: string;
  placeholder?: string;
}

export interface DialogRequest extends Required<Pick<DialogOptions, 'message'>> {
  id: string;
  kind: DialogKind;
  title?: string;
  confirmLabel?: string;
  cancelLabel?: string;
  defaultValue?: string;
  inputLabel?: string;
  placeholder?: string;
  /** A choice dialog's buttons. */
  choices?: readonly DialogChoice[];
  tone: DialogTone;
  resolve: (value: boolean | string | null) => void;
}

const listeners = new Set<() => void>();
let queue: DialogRequest[] = [];

function makeId() {
  if (typeof crypto !== 'undefined' && crypto.randomUUID) return crypto.randomUUID();
  return `dialog-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
}

function emit() {
  listeners.forEach(listener => listener());
}

function enqueueDialog(kind: 'alert' | 'confirm', input: string | DialogOptions): Promise<boolean> {
  const options: DialogOptions = typeof input === 'string' ? { message: input } : input;
  return new Promise(resolve => {
    queue = [
      ...queue,
      {
        id: makeId(),
        kind,
        title: options.title,
        message: options.message,
        confirmLabel: options.confirmLabel,
        cancelLabel: options.cancelLabel,
        tone: options.tone ?? 'default',
        resolve: value => resolve(Boolean(value)),
      },
    ];
    emit();
  });
}

function enqueuePrompt(input: string | PromptDialogOptions): Promise<string | null> {
  const options: PromptDialogOptions = typeof input === 'string' ? { message: input } : input;
  return new Promise(resolve => {
    queue = [
      ...queue,
      {
        id: makeId(),
        kind: 'prompt',
        title: options.title,
        message: options.message,
        confirmLabel: options.confirmLabel,
        cancelLabel: options.cancelLabel,
        defaultValue: options.defaultValue,
        inputLabel: options.inputLabel,
        placeholder: options.placeholder,
        tone: options.tone ?? 'default',
        resolve: value => resolve(typeof value === 'string' ? value : null),
      },
    ];
    emit();
  });
}

export async function alertDialog(input: string | DialogOptions): Promise<void> {
  await enqueueDialog('alert', input);
}

export function confirmDialog(input: string | DialogOptions): Promise<boolean> {
  return enqueueDialog('confirm', input);
}

export function promptDialog(input: string | PromptDialogOptions): Promise<string | null> {
  return enqueuePrompt(input);
}

/**
 * A question with more answers than yes and no ("Save", "Discard", "Cancel").
 * Resolves to the value of the chosen button, or null when the dialog was
 * dismissed without one, or closed by `moot` because nothing is left to ask.
 */
export function choiceDialog<T extends string>(options: ChoiceDialogOptions<T>, moot?: AbortSignal): Promise<T | null> {
  const id = makeId();
  const values = new Set<string>(options.choices.map(choice => choice.value));
  moot?.addEventListener('abort', () => resolveDialog(id, null));
  return new Promise(resolve => {
    queue = [
      ...queue,
      {
        id,
        kind: 'choice',
        title: options.title,
        message: options.message,
        choices: options.choices,
        tone: 'default',
        resolve: value => resolve(typeof value === 'string' && values.has(value) ? value as T : null),
      },
    ];
    emit();
  });
}

export function resolveDialog(id: string, value: boolean | string | null): void {
  const request = queue.find(dialog => dialog.id === id);
  if (!request) return;

  queue = queue.filter(dialog => dialog.id !== id);
  request.resolve(value);
  emit();
}

export function subscribeDialogs(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function getDialogSnapshot(): DialogRequest[] {
  return queue;
}

export function useDialogQueue(): DialogRequest[] {
  return useSyncExternalStore(subscribeDialogs, getDialogSnapshot, getDialogSnapshot);
}
