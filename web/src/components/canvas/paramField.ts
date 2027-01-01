// What every typed ParamControl field shares: the value as typed (local
// state), whether the user edited it, the reason it is not valid, and what
// focus, Escape, Enter and blur do. ParamControl only chooses and draws the
// control; the node body (NodeWidgets) uses moveFieldFocus for Tab.
//
// Only a real edit commits: focusing and leaving a field must not write a
// default the node does not store. On the node, Enter in a one-line field
// commits and gives the keyboard back to the canvas (leaveFieldForNode), so
// a key pressed next is a canvas shortcut, never a character in a field the
// user did not choose; Escape puts back what the field held when it was
// focused and leaves it. In the inspector, Enter commits and keeps the field,
// and Escape in a field with an edit puts the stored value back and leaves
// the panel open. A field that leaves the
// page while it has the focus (its node collapsed or deleted by someone
// else, its parameter linked) drops what was typed and not yet committed, as
// Escape does: whatever holds the node by then may not be the node it was
// typed for. Everything else that ends an edit on the canvas (a press
// elsewhere, the field going out of sight) is in hooks/useFieldFocusGuard.
import { useEffect, useLayoutEffect, useRef, useState, type KeyboardEvent } from 'react';
import type { TFunction } from 'i18next';
import { useTranslation } from 'react-i18next';
import type { InputSpec } from '../../types';
import { isColorParam } from '../../utils/nodeLayout';
import { severalText, type NumberError } from '../../utils/paramValidation';
import { isFileParamSpec } from './FileParamControl';

type Field = HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement | HTMLButtonElement;

/** Where Tab goes from the last field (1) of a step with results, or from its first one (-1). */
function besideFields(body: Element, direction: 1 | -1): HTMLButtonElement | undefined {
  const step = body.closest('.bio-node');
  const first = step?.querySelector<HTMLButtonElement>('.bio-node-results button:not(:disabled)');
  if (!first || direction === 1) return first ?? undefined;
  return [...step!.querySelectorAll<HTMLButtonElement>('.bio-node-header button:not(:disabled)')].pop();
}

/**
 * Moves the focus from `from` to the next (1) or previous (-1) control of the
 * node body it is in, wrapping round inside that node. Where the last run left
 * results on the step, it goes on to those behind the last field, and before
 * the first one back to the header, whose eye lists them. Returns false when
 * `from` is not in a node body.
 */
export function moveFieldFocus(from: Element, direction: 1 | -1): boolean {
  const body = from.closest('.bio-node-widgets');
  if (!body) return false;
  // The fields of the node body, in the order they are drawn.
  const fields = Array.from(body.querySelectorAll<Field>('input, select, textarea, button'))
    .filter(field => !field.disabled && field.type !== 'hidden');
  const index = fields.indexOf(from as Field);
  if (index < 0 || fields.length === 0) return false;
  const next = fields[index + direction] ?? besideFields(body, direction) ?? fields[(index + direction + fields.length) % fields.length];
  // The page must not scroll the canvas to show it: the canvas brings a
  // field it cannot show into sight by moving the view (useFieldFocusGuard).
  next.focus({ preventScroll: true });
  if (next instanceof HTMLInputElement && /^(text|password)$/.test(next.type)) next.select();
  return true;
}

/**
 * Ends the edit of a field on a node and gives the keyboard back to the
 * canvas: the node takes the focus (it stays selected, arrow keys move it,
 * the canvas shortcuts apply), or, where the node cannot hold the focus,
 * the page does.
 */
export function leaveFieldForNode(field: HTMLElement): void {
  const node = field.closest<HTMLElement>('.react-flow__node');
  if (node && node.tabIndex >= 0) node.focus({ preventScroll: true });
  else field.blur();
}

/**
 * Whether ParamControl lays the parameter's label out on a row of its own,
 * above a control as wide as the node (JSON, text of several lines, a file
 * path), rather than in the node's label column. ParamControl decides its
 * layout with this, so the node body's label column and the control agree.
 */
export function labelOnOwnRow(pKey: string, spec: InputSpec): boolean {
  if (spec.type === 'BOOLEAN' || (Array.isArray(spec.options) && spec.options.length > 0)) return false;
  if (spec.type === 'INT' || spec.type === 'FLOAT') return false;
  if (spec.type === 'JSON') return true;
  return !isColorParam(pKey, spec) && (Boolean(spec.multiline) || isFileParamSpec(spec));
}

export type FieldError = NumberError | 'invalid-json';

/** Why a text is not a value of the parameter, in words. */
export function fieldErrorText(t: TFunction, kind: FieldError, spec: Pick<InputSpec, 'min' | 'max'>): string {
  switch (kind) {
    case 'not-a-number': return t('canvas.field.notANumber');
    case 'below-min': return t('canvas.field.belowMin', { min: spec.min });
    case 'above-max': return t('canvas.field.aboveMax', { max: spec.max });
    case 'not-integer': return t('canvas.field.notInteger');
    case 'too-large': return t('canvas.field.tooLarge');
    default: return t('canvas.field.invalidJson');
  }
}

export interface ParamFieldOptions {
  spec: InputSpec;
  /** The stored value; undefined shows the spec's default. */
  value: unknown;
  /** The value shown: the stored one, else the spec's default. */
  external: unknown;
  /** The value is typed as a text that is not the value itself (a number, several values), so the local state is that text. */
  asText: boolean;
  /** The field is on the node body (not in the inspector). */
  onNode: boolean;
  onCommit: (value: unknown) => void;
}

export function useParamField({ spec, value, external, asText, onNode, onCommit }: ParamFieldOptions) {
  const { t } = useTranslation();
  const textOf = (from: unknown) => (asText ? severalText(from, Boolean(spec.brings_in)) : from);
  const held = textOf(external);
  // As text too: a list that comes again with the same values is no change from outside.
  const stored = textOf(value);
  const [local, setLocal] = useState<unknown>(held);
  const [error, setError] = useState<FieldError | null>(null);
  // An edit has been committed here: from then on an empty required field is
  // marked, as a number's reason shows only once the user has left the field.
  const [settled, setSettled] = useState(false);
  const edited = useRef(false);
  // The number or JSON field, whose reason is cleared when its value changes from outside.
  const checkedField = useRef<HTMLInputElement & HTMLTextAreaElement>(null);
  // What the field held when it was focused, which Escape on the node puts back.
  const onFocusState = useRef<{ local: unknown; edited: boolean; error: FieldError | null } | null>(null);
  // The blur that follows an Escape leaves the field and commits nothing.
  const leavingWithoutCommit = useRef(false);
  // Resync when the param changes from outside (undo/redo, collab, reset).
  useEffect(() => {
    setLocal(held);
    setError(null);
    checkedField.current?.setCustomValidity('');
    edited.current = false;
    // A field that has the focus while its value changes from outside (a
    // collaborator, a commit that keeps the inspector's field focused) holds
    // the new value from then on.
    if (onFocusState.current) onFocusState.current = { local: held, edited: false, error: null };
  }, [held, stored]);
  // Removed while focused: the browser blurs the field as it goes, and that
  // blur commits nothing.
  useLayoutEffect(() => {
    leavingWithoutCommit.current = false;
    return () => { leavingWithoutCommit.current = true; };
  }, []);
  const change = (next: unknown) => { setLocal(next); edited.current = true; };
  // The field holds text that is not what is stored: an edit of its own that Ctrl+Z takes back.
  const pending = local !== held;
  const commit = (next: unknown) => {
    if (!edited.current) return;
    edited.current = false;
    setSettled(true);
    // As it will be shown: a text that stands for the value already stored
    // (4.0 for 4) changes nothing outside that would bring it here.
    setLocal(textOf(next ?? spec.default));
    onCommit(next);
  };

  const errorMessage = (kind: FieldError): string => fieldErrorText(t, kind, spec);
  // The field's own validity says what the message under it says.
  const showError = (target: HTMLInputElement | HTMLTextAreaElement, kind: FieldError | null) => {
    setError(kind);
    target.setCustomValidity(kind ? errorMessage(kind) : '');
  };

  const onFocus = () => {
    onFocusState.current = { local, edited: edited.current, error };
    leavingWithoutCommit.current = false;
  };
  const onEscape = (event: KeyboardEvent<HTMLInputElement | HTMLTextAreaElement>) => {
    if (onNode) {
      const saved = onFocusState.current;
      const target = event.currentTarget;
      setLocal(saved ? saved.local : local);
      edited.current = saved?.edited ?? false;
      showError(target, saved?.error ?? null);
      leavingWithoutCommit.current = true;
      target.blur();
      return;
    }
    if (!edited.current) return;
    // Claimed, so the panel's Escape leaves it open.
    event.preventDefault();
    edited.current = false;
    setLocal(held);
    showError(event.currentTarget, null);
  };
  /**
   * Enter in a one-line field: commit and, on the node, end the edit. Text
   * that is not a valid number keeps the field, with its reason.
   */
  const onEnter = (event: KeyboardEvent<HTMLInputElement>, commitHere: () => boolean) => {
    event.preventDefault();
    if (!commitHere()) return;
    if (onNode) leaveFieldForNode(event.currentTarget);
  };
  const skipBlur = () => {
    if (!leavingWithoutCommit.current) return false;
    leavingWithoutCommit.current = false;
    return true;
  };

  return {
    local, setLocal, error, settled, edited, pending, checkedField, change, commit, errorMessage, showError, onFocus, onEscape,
    onEnter, skipBlur,
  };
}
