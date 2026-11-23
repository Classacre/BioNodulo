// What every typed ParamControl field shares: the value as typed (local
// state), whether the user edited it, the reason it is not valid, and what
// focus, Escape, Enter and blur do. ParamControl only chooses and draws the
// control; the node body (NodeWidgets) uses moveFieldFocus for Tab.
//
// Only a real edit commits: focusing and leaving a field must not write a
// default the node does not store. On the node, Escape puts back what the
// field held when it was focused and leaves it. In the dialog, Escape in a
// field with an edit puts the stored value back and leaves the dialog open.
import { useEffect, useRef, useState, type KeyboardEvent } from 'react';
import { useTranslation } from 'react-i18next';
import type { InputSpec } from '../../types';
import type { NumberError } from '../../utils/paramValidation';

type Field = HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement | HTMLButtonElement;

/**
 * Moves the focus from `from` to the next (1) or previous (-1) control of the
 * node body it is in, wrapping round inside that node. Returns false when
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
  const next = fields[(index + direction + fields.length) % fields.length];
  next.focus();
  if (next instanceof HTMLInputElement && next.type === 'text') next.select();
  return true;
}

export type FieldError = NumberError | 'invalid-json';

/** The text a number field starts from: the stored number, or text a value was stored as. */
function numberText(value: unknown): string {
  if (value === undefined || value === null) return '';
  return String(value);
}

export interface ParamFieldOptions {
  spec: InputSpec;
  /** The stored value; undefined shows the spec's default. */
  value: unknown;
  /** The value shown: the stored one, else the spec's default. */
  external: unknown;
  /** The field is a number typed as text, so its local state is a string. */
  isNumberField: boolean;
  /** The field is on the node body (not in the dialog or inspector). */
  onNode: boolean;
  onCommit: (value: unknown) => void;
}

export function useParamField({ spec, value, external, isNumberField, onNode, onCommit }: ParamFieldOptions) {
  const { t } = useTranslation();
  const [local, setLocal] = useState<unknown>(() => (isNumberField ? numberText(external) : external));
  const [error, setError] = useState<FieldError | null>(null);
  const edited = useRef(false);
  // The number or JSON field, whose own validity the dialog checks before it closes.
  const checkedField = useRef<HTMLInputElement & HTMLTextAreaElement>(null);
  // What the field held when it was focused, which Escape on the node puts back.
  const onFocusState = useRef<{ local: unknown; edited: boolean; error: FieldError | null } | null>(null);
  // The blur that follows an Escape leaves the field and commits nothing.
  const leavingWithoutCommit = useRef(false);
  // Resync when the param changes from outside (undo/redo, collab, reset).
  useEffect(() => {
    const next = isNumberField ? numberText(external) : external;
    setLocal(next);
    setError(null);
    checkedField.current?.setCustomValidity('');
    edited.current = false;
    // A field that keeps the focus through a commit (Enter in a node's only
    // field) holds the committed value from then on.
    if (onFocusState.current) onFocusState.current = { local: next, edited: false, error: null };
  }, [external, value, isNumberField]);
  const change = (next: unknown) => { setLocal(next); edited.current = true; };
  const commit = (next: unknown) => {
    if (!edited.current) return;
    edited.current = false;
    onCommit(next);
  };

  const errorMessage = (kind: FieldError): string => {
    switch (kind) {
      case 'not-a-number': return t('canvas.field.notANumber');
      case 'below-min': return t('canvas.field.belowMin', { min: spec.min });
      case 'above-max': return t('canvas.field.aboveMax', { max: spec.max });
      case 'not-integer': return t('canvas.field.notInteger');
      case 'too-large': return t('canvas.field.tooLarge');
      default: return t('canvas.field.invalidJson');
    }
  };
  // The dialog keeps itself open while a field reports an error, so the
  // field's own validity says so too.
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
    // Claimed, so the dialog's Escape leaves it open (see state/dialogStack).
    event.preventDefault();
    edited.current = false;
    setLocal(isNumberField ? numberText(external) : external);
    showError(event.currentTarget, null);
  };
  /** Enter in a one-line field: commit (through the blur) and go on to the next field. */
  const onEnter = (event: KeyboardEvent<HTMLInputElement>, commitHere: () => boolean) => {
    event.preventDefault();
    if (!commitHere()) return;
    if (onNode) moveFieldFocus(event.currentTarget, 1);
  };
  const skipBlur = () => {
    if (!leavingWithoutCommit.current) return false;
    leavingWithoutCommit.current = false;
    return true;
  };

  return {
    local, setLocal, error, edited, checkedField, change, commit, errorMessage, showError, onFocus, onEscape, onEnter,
    skipBlur,
  };
}
