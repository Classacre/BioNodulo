// One parameter's control, chosen from its spec: a checkbox or a three-way
// choice for booleans, a select for options, a slider or number field, a JSON
// box, a colour swatch, a file path with Browse, a text field or a multiline
// box. The node body and the properties dialog render the same control, so a
// value is parsed and committed the same way wherever it is edited.
//
// Typed values (text, numbers, sliders, colours, JSON) are edited as local
// state and committed on blur, Enter or slider release, so a keystroke never
// rebuilds the workflow; toggles and choices commit at once. Only a real edit
// commits: focusing and leaving a field must not write a default the node does
// not store. A number or JSON text that does not parse stays as typed, with a
// message under the field, and nothing is committed until it is fixed.
//
// On the node, Enter in a one-line field commits and goes to the next field,
// and Escape puts back what the field held when it was focused and leaves it.
// In the dialog, Escape in a field with an edit puts the stored value back and
// leaves the dialog open, as in Settings.
import '../../styles/ux/node-body.css';
import {
  useEffect, useId, useRef, useState, type ChangeEvent, type FocusEvent, type KeyboardEvent, type ReactNode,
} from 'react';
import { useTranslation } from 'react-i18next';
import type { InputSpec } from '../../types';
import {
  formatJsonWidgetValue, isColorParam, parseJsonWidgetValue, parseNumericWidgetValue, toHexColor,
} from '../../utils/nodeLayout';
import { paramLabel } from '../../utils/paramLabels';
import { stepNumber, validateNumber, type NumberError } from '../../utils/paramValidation';
import FileParamControl, { isFileParamSpec } from './FileParamControl';

export type ParamControlVariant = 'node' | 'dialog' | 'inspector';

interface Look {
  field: string;
  label?: string;
  control?: string;
  bool: string;
  slider?: string;
  color?: string;
  value?: string;
  block?: string;
}

// On the node, `nodrag`/`nopan` stop a control from dragging the node or
// panning the canvas; the canvas tooltip describes the parameter there. The
// inspector lays fields out like the dialog.
const DIALOG_LOOK: Look = { field: 'bio-props-field', bool: 'bio-props-bool' };
const LOOKS: Record<ParamControlVariant, Look> = {
  node: {
    field: 'bio-widget nodrag nopan',
    label: 'bio-widget-label',
    control: 'nodrag nopan',
    bool: 'bio-widget-bool',
    slider: 'bio-widget-slider',
    color: 'bio-widget-color',
    value: 'bio-widget-value',
    block: 'bio-widget-block',
  },
  dialog: DIALOG_LOOK,
  inspector: DIALOG_LOOK,
};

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

export interface ParamControlProps {
  pKey: string;
  spec: InputSpec;
  /** The stored value; undefined shows the spec's default. */
  value: unknown;
  /** The parameter may be left unset, so the tool uses its own default. */
  optional: boolean;
  onCommit: (value: unknown) => void;
  variant: ParamControlVariant;
}

type FieldError = NumberError | 'invalid-json';

/** The text a number field starts from: the stored number, or text a value was stored as. */
function numberText(value: unknown): string {
  if (value === undefined || value === null) return '';
  return String(value);
}

export default function ParamControl({ pKey, spec, value, optional, onCommit, variant }: ParamControlProps) {
  const { t } = useTranslation();
  const look = LOOKS[variant];
  const label = paramLabel(pKey, spec);
  const errorId = useId();
  const external = value ?? spec.default;
  const isNumberField = (spec.type === 'INT' || spec.type === 'FLOAT') && !(Array.isArray(spec.options) && spec.options.length > 0);
  const initial = () => (isNumberField ? numberText(external) : external);
  const [local, setLocal] = useState<unknown>(initial);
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
    if (variant === 'node') {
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
    if (variant === 'node') moveFieldFocus(event.currentTarget, 1);
  };
  const skipBlur = () => {
    if (!leavingWithoutCommit.current) return false;
    leavingWithoutCommit.current = false;
    return true;
  };

  const errorNote = error ? <span className="bio-field-error" id={errorId}>{errorMessage(error)}</span> : null;
  const field = (control: ReactNode, modifier?: string) => (
    <>
      <label className={modifier ? `${look.field} ${modifier}` : look.field}>
        <span className={look.label}>{label}</span>
        {control}
      </label>
      {errorNote}
    </>
  );
  const invalidProps = error ? { 'aria-invalid': true, 'aria-describedby': errorId } as const : {};
  // A choice commits at once, so on the node Escape only leaves it.
  const leaveOnEscape = (event: KeyboardEvent<HTMLElement>) => {
    if (event.key === 'Escape' && variant === 'node') event.currentTarget.blur();
  };

  if (spec.type === 'BOOLEAN') {
    if (optional && spec.default == null) {
      return field(
        <select className={look.control} value={external == null ? '' : String(external)} onKeyDown={leaveOnEscape}
          onChange={e => onCommit(e.target.value === '' ? undefined : e.target.value === 'true')}>
          <option value="">{t('canvas.field.useToolDefault')}</option>
          <option value="true">{t('canvas.field.true')}</option>
          <option value="false">{t('canvas.field.false')}</option>
        </select>,
      );
    }
    return field(
      <input type="checkbox" checked={Boolean(external)} onKeyDown={leaveOnEscape} onChange={e => onCommit(e.target.checked)} />,
      look.bool,
    );
  }

  if (Array.isArray(spec.options) && spec.options.length > 0) {
    return field(
      <select
        className={look.control}
        value={String(external ?? '')}
        onKeyDown={leaveOnEscape}
        onChange={e => onCommit(e.target.value === '' && !spec.options?.includes('') ? undefined : e.target.value)}
      >
        {!spec.options.includes('') && (
          <option value="">{optional ? t('canvas.field.useToolDefault') : t('canvas.field.chooseValue')}</option>
        )}
        {spec.options.map(opt => <option key={opt} value={opt}>{opt}</option>)}
      </select>,
    );
  }

  if (spec.type === 'INT' || spec.type === 'FLOAT') {
    const step = spec.step ?? (spec.type === 'INT' ? 1 : 0.1);
    if (spec.display === 'slider' && (!optional || typeof spec.default === 'number') && typeof spec.min === 'number' && typeof spec.max === 'number') {
      const num = local == null || local === '' ? NaN : Number(local);
      const shown = Number.isFinite(num) ? num : spec.min;
      const coerce = (v: string) => parseNumericWidgetValue(v, spec.type);
      return field(
        <span className="bio-widget-slider-control">
          <input
            type="range"
            className={look.control}
            min={spec.min}
            max={spec.max}
            step={step}
            value={shown}
            onChange={e => change(coerce(e.target.value))}
            onPointerUp={e => commit(coerce(e.currentTarget.value))}
            onFocus={onFocus}
            onBlur={e => { if (!skipBlur()) commit(coerce(e.target.value)); }}
            onKeyDown={e => { if (e.key === 'Escape') onEscape(e); }}
          />
          <output className={look.value}>{shown}</output>
        </span>,
        look.slider,
      );
    }
    const text = String(local ?? '');
    // Checks the text, shows why it is not a number, and commits it when it is.
    const settle = (target: HTMLInputElement): boolean => {
      const check = validateNumber(target.value, spec);
      if ('error' in check) {
        showError(target, check.error);
        return false;
      }
      showError(target, null);
      commit(check.value);
      return true;
    };
    return field(
      <input
        ref={checkedField}
        type="text"
        inputMode="decimal"
        autoComplete="off"
        spellCheck={false}
        className={look.control}
        value={text}
        placeholder={optional ? t('canvas.field.useToolDefault') : undefined}
        {...invalidProps}
        onChange={e => {
          change(e.target.value);
          // Once a reason shows, it follows the text until the text is right.
          if (error) {
            const check = validateNumber(e.target.value, spec);
            showError(e.target, 'error' in check ? check.error : null);
          }
        }}
        onFocus={onFocus}
        onBlur={e => { if (!skipBlur() && edited.current) settle(e.target); }}
        onKeyDown={e => {
          if (e.key === 'Escape') onEscape(e);
          else if (e.key === 'Enter') onEnter(e, () => !edited.current || settle(e.currentTarget));
          else if (e.key === 'ArrowUp' || e.key === 'ArrowDown') {
            e.preventDefault();
            const check = validateNumber(e.currentTarget.value, spec);
            const stored = Number(external);
            const from = 'value' in check && check.value !== undefined ? check.value
              : Number.isFinite(stored) && external !== '' && external != null ? stored : (spec.min ?? 0);
            change(String(stepNumber(from, e.key === 'ArrowUp' ? 1 : -1, step, spec)));
            showError(e.currentTarget, null);
          }
        }}
      />,
    );
  }

  if (spec.type === 'JSON') {
    return field(
      <textarea
        ref={checkedField}
        className={look.control}
        value={formatJsonWidgetValue(local)}
        {...invalidProps}
        onChange={e => change(e.target.value)}
        onFocus={onFocus}
        onKeyDown={e => { if (e.key === 'Escape') onEscape(e); }}
        onBlur={e => {
          if (skipBlur()) return;
          if (!edited.current) {
            showError(e.target, null);
            return;
          }
          try {
            commit(optional && !e.target.value.trim() ? undefined : parseJsonWidgetValue(e.target.value));
            showError(e.target, null);
          } catch {
            showError(e.target, 'invalid-json');
          }
        }}
      />,
      look.block,
    );
  }

  if (isColorParam(pKey, spec)) {
    return field(
      <input
        type="color"
        className={look.control}
        value={toHexColor(local)}
        onChange={e => change(e.target.value)}
        onFocus={onFocus}
        onBlur={e => { if (!skipBlur()) commit(e.target.value); }}
        onKeyDown={e => { if (e.key === 'Escape') onEscape(e); }}
      />,
      look.color,
    );
  }

  // Multiline strings need a textarea: text inputs strip line breaks even when
  // the user only focuses the field.
  const textValue = (target: HTMLInputElement | HTMLTextAreaElement) =>
    (optional && spec.default !== '' && target.value === '' ? undefined : target.value);
  const stringProps = {
    className: look.control,
    value: String(local ?? ''),
    onChange: (e: ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => change(e.target.value),
    onFocus,
    onBlur: (e: FocusEvent<HTMLInputElement | HTMLTextAreaElement>) => { if (!skipBlur()) commit(textValue(e.target)); },
  };
  if (spec.multiline) {
    return field(
      <textarea {...stringProps} rows={3} onKeyDown={e => { if (e.key === 'Escape') onEscape(e); }} />,
      look.block,
    );
  }
  const input = (
    <input
      type="text"
      {...stringProps}
      onKeyDown={e => {
        if (e.key === 'Escape') onEscape(e);
        else if (e.key === 'Enter') onEnter(e, () => { commit(textValue(e.currentTarget)); return true; });
      }}
    />
  );
  if (isFileParamSpec(spec)) {
    return field(
      <FileParamControl spec={spec} label={label} onPick={path => {
        setLocal(path);
        edited.current = true;
        commit(path);
      }}>
        {input}
      </FileParamControl>,
      variant === 'node' ? 'bio-widget-file' : undefined,
    );
  }
  return field(input);
}
