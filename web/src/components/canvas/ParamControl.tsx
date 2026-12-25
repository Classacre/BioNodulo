// One parameter's control, chosen from its spec: a checkbox or a three-way
// choice for booleans, a select for options (a text field where they do not
// hold: options_when), a slider or number field, a JSON box, a colour swatch,
// a file path with Browse, a text field or a multiline box. The node body and
// the inspector render the same control, so a value is parsed and committed
// the same way wherever it is edited.
//
// Typed values (text, numbers, sliders, colours, JSON) are edited as local
// state and committed on blur, Enter or slider release, so a keystroke never
// rebuilds the workflow; toggles and choices commit at once. Only a real edit
// commits: focusing and leaving a field must not write a default the node does
// not store. A number or JSON text that does not parse stays as typed, with a
// message under the field, and nothing is committed until it is fixed. An
// empty required text, path or number field says "Required" as its
// placeholder, and once an edit has left it empty it has the red edge of a
// field in error (requiredParamUnset).
//
// On the node, Enter in a one-line field commits and gives the keyboard back
// to the canvas (Tab goes to the next field), and Escape puts back what the
// field held when it was focused and leaves it.
// In the inspector, Enter commits and keeps the field, and Escape in a field
// with an edit puts the stored value back and leaves the panel open, as in
// Settings. That editing state and those keys are in paramField
// (useParamField). Text of several lines, JSON and a file path take a row of
// their own under the label (labelOnOwnRow), wherever the control is drawn.
import '../../styles/ux/node-body.css';
import { useId, type ChangeEvent, type FocusEvent, type KeyboardEvent, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import type { InputSpec } from '../../types';
import { gathersLinks } from '../../utils/inputLinks';
import {
  chosenValue, formatJsonWidgetValue, isColorParam, namesIn, parseJsonWidgetValue, parseNumericWidgetValue, toHexColor,
} from '../../utils/nodeLayout';
import { paramLabel } from '../../utils/paramLabels';
import { isBlankValue, requiredParamUnset, stepNumber, validateNumber } from '../../utils/paramValidation';
import FileParamControl, { isFileParamSpec } from './FileParamControl';
import { labelOnOwnRow, useParamField } from './paramField';

export type ParamControlVariant = 'node' | 'inspector';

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
// panning the canvas; the canvas tooltip describes the parameter there. In the
// inspector the label and the control are laid out by the parameter's row
// (styles/ux/inspector.css), which also shows the raw name and description.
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
  inspector: {
    field: 'inspector-field',
    label: 'inspector-param-label',
    bool: 'is-bool',
    slider: 'is-slider',
    color: 'is-color',
    block: 'is-block',
  },
};

export interface ParamControlProps {
  pKey: string;
  spec: InputSpec;
  /** The stored value; undefined shows the spec's default. */
  value: unknown;
  /** The parameter may be left unset, so the tool uses its own default. */
  optional: boolean;
  /** With the node's other values the options do not hold and any text is a value (takesFreeText). */
  freeText?: boolean;
  onCommit: (value: unknown) => void;
  variant: ParamControlVariant;
}

export default function ParamControl({ pKey, spec, value, optional, freeText = false, onCommit, variant }: ParamControlProps) {
  const { t } = useTranslation();
  const look = LOOKS[variant];
  const label = paramLabel(pKey, spec);
  const errorId = useId();
  const external = value ?? spec.default;
  const choices = !freeText && Array.isArray(spec.options) ? spec.options : [];
  const isNumberField = (spec.type === 'INT' || spec.type === 'FLOAT') && choices.length === 0;
  const {
    local, setLocal, error, settled, edited, pending, checkedField, change, commit, errorMessage, showError, onFocus, onEscape,
    onEnter, skipBlur,
  } = useParamField({ spec, value, external, isNumberField, onNode: variant === 'node', onCommit });

  const errorNote = error ? <span className="bio-field-error" id={errorId}>{errorMessage(error)}</span> : null;
  const ownRow = labelOnOwnRow(pKey, spec) ? look.block : undefined;
  // In the inspector, where Enter keeps the caret in the field, Ctrl+Z takes
  // back the workflow's last change unless the field holds an edit of its own
  // (canvas.undo reads the mark).
  const field = (control: ReactNode, modifier?: string) => (
    <>
      <label
        className={modifier ? `${look.field} ${modifier}` : look.field}
        data-pending={variant === 'inspector' && pending ? '' : undefined}
      >
        <span className={look.label}>{label}</span>
        {control}
      </label>
      {errorNote}
    </>
  );
  // An emptied number goes back to the default; emptied text is stored empty.
  const typed = isNumberField && isBlankValue(local) ? undefined : local;
  const markRequired = !optional && isBlankValue(spec.default);
  const missing = markRequired && settled && !error && requiredParamUnset({ required: true, linked: false, value: typed, spec });
  const invalidProps = error ? { 'aria-invalid': true, 'aria-describedby': errorId } as const
    : missing ? { 'aria-invalid': true } as const : {};
  const requiredProps = markRequired ? { 'aria-required': true, placeholder: t('canvas.field.required') } as const : {};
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

  if (choices.length > 0) {
    // A text stored while any text was a value: shown, so the field does not look unset.
    const other = spec.options_when && !isBlankValue(String(external ?? '')) && chosenValue(spec, String(external)) === undefined
      ? String(external) : null;
    return field(
      <select
        className={look.control}
        value={String(external ?? '')}
        onKeyDown={leaveOnEscape}
        onChange={e => onCommit(chosenValue(spec, e.target.value))}
      >
        {!choices.includes('') && (
          <option value="">{optional ? t('canvas.field.useToolDefault') : t('canvas.field.chooseValue')}</option>
        )}
        {other !== null && <option value={other}>{other}</option>}
        {choices.map(opt => <option key={opt} value={opt}>{opt}</option>)}
      </select>,
    );
  }

  if (spec.type === 'INT' || spec.type === 'FLOAT') {
    const step = spec.step ?? (spec.type === 'INT' ? 1 : 0.1);
    // A slider always stands at a value, so a number that can be unset is typed.
    if (spec.display === 'slider' && typeof spec.default === 'number' && typeof spec.min === 'number' && typeof spec.max === 'number') {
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
        {...requiredProps}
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
      ownRow,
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
  const textValue = (target: HTMLInputElement | HTMLTextAreaElement) => {
    // Several names where the input takes them, as the bulk edit stores them.
    if (freeText && gathersLinks(spec)) return isBlankValue(target.value) ? undefined : namesIn(target.value);
    return optional && spec.default !== '' && target.value === '' ? undefined : target.value;
  };
  const stringProps = {
    ...requiredProps,
    ...invalidProps,
    className: look.control,
    value: String(local ?? ''),
    onChange: (e: ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => change(e.target.value),
    onFocus,
    onBlur: (e: FocusEvent<HTMLInputElement | HTMLTextAreaElement>) => { if (!skipBlur()) commit(textValue(e.target)); },
  };
  if (spec.multiline) {
    return field(
      <textarea {...stringProps} rows={3} onKeyDown={e => { if (e.key === 'Escape') onEscape(e); }} />,
      ownRow,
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
      // On the node the Browse button stands beside the path.
      variant === 'node' ? 'bio-widget-file' : ownRow,
    );
  }
  return field(input);
}
