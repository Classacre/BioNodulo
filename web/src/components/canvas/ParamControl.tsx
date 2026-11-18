// One parameter's control, chosen from its spec: a checkbox or a three-way
// choice for booleans, a select for options, a slider or number field, a JSON
// box, a colour swatch, a text field or a multiline box. The node body and the
// properties dialog render the same control, so a value is parsed and committed
// the same way wherever it is edited.
//
// Typed values (text, numbers, sliders, colours, JSON) are edited as local
// state and committed on blur or slider release, so a keystroke never rebuilds
// the workflow; toggles and choices commit at once. Only a real edit commits:
// focusing and leaving a field must not write a default the node does not store.
// In the dialog, Escape in a field with an edit puts the stored value back and
// leaves the dialog open, as in Settings; on the node, Escape is the canvas's.
import { useEffect, useRef, useState, type ChangeEvent, type FocusEvent, type KeyboardEvent, type ReactNode } from 'react';
import type { InputSpec } from '../../types';
import {
  formatJsonWidgetValue, isColorParam, parseJsonWidgetValue, parseNumericWidgetValue, toHexColor,
} from '../../utils/nodeLayout';

export type ParamControlVariant = 'node' | 'dialog' | 'inspector';

interface Look {
  field: string;
  label?: string;
  control?: string;
  bool: string;
  slider?: string;
  color?: string;
  value?: string;
  /** Show the parameter's description as the field's tooltip. */
  tooltips: boolean;
}

// On the node, `nodrag`/`nopan` stop a control from dragging the node or
// panning the canvas. The inspector lays fields out like the dialog.
const DIALOG_LOOK: Look = { field: 'bio-props-field', bool: 'bio-props-bool', tooltips: false };
const LOOKS: Record<ParamControlVariant, Look> = {
  node: {
    field: 'bio-widget nodrag nopan',
    label: 'bio-widget-label',
    control: 'nodrag nopan',
    bool: 'bio-widget-bool',
    slider: 'bio-widget-slider',
    color: 'bio-widget-color',
    value: 'bio-widget-value',
    tooltips: true,
  },
  dialog: DIALOG_LOOK,
  inspector: DIALOG_LOOK,
};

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

export default function ParamControl({ pKey, spec, value, optional, onCommit, variant }: ParamControlProps) {
  const look = LOOKS[variant];
  const label = spec.label || pKey;
  const external = value ?? spec.default;
  const [local, setLocal] = useState<unknown>(external);
  const edited = useRef(false);
  // Resync when the param changes from outside (undo/redo, collab, reset).
  useEffect(() => { setLocal(external); edited.current = false; }, [external, value]);
  const change = (next: unknown) => { setLocal(next); edited.current = true; };
  const commit = (next: unknown) => {
    if (!edited.current) return;
    edited.current = false;
    onCommit(next);
  };
  const revertOnEscape = (event: KeyboardEvent<HTMLInputElement | HTMLTextAreaElement>) => {
    if (event.key !== 'Escape' || variant === 'node' || !edited.current) return;
    // Claimed, so the dialog's Escape leaves it open (see state/dialogStack).
    event.preventDefault();
    edited.current = false;
    setLocal(external);
    event.currentTarget.setCustomValidity('');
  };
  const field = (control: ReactNode, modifier?: string, tooltip: string = spec.tooltip || label) => (
    <label className={modifier ? `${look.field} ${modifier}` : look.field} title={look.tooltips ? tooltip : undefined}>
      <span className={look.label}>{label}</span>
      {control}
    </label>
  );

  if (spec.type === 'BOOLEAN') {
    if (optional && spec.default == null) {
      return field(
        <select value={external == null ? '' : String(external)}
          onChange={e => onCommit(e.target.value === '' ? undefined : e.target.value === 'true')}>
          <option value="">Use tool default</option>
          <option value="true">True</option>
          <option value="false">False</option>
        </select>,
      );
    }
    return field(
      <input type="checkbox" checked={Boolean(external)} onChange={e => onCommit(e.target.checked)} />,
      look.bool,
    );
  }

  if (Array.isArray(spec.options) && spec.options.length > 0) {
    return field(
      <select
        className={look.control}
        value={String(external ?? '')}
        onChange={e => onCommit(e.target.value === '' && !spec.options?.includes('') ? undefined : e.target.value)}
      >
        {!spec.options.includes('') && <option value="">{optional ? 'Use tool default' : 'Choose a value'}</option>}
        {spec.options.map(opt => <option key={opt} value={opt}>{opt}</option>)}
      </select>,
    );
  }

  if (spec.type === 'INT' || spec.type === 'FLOAT') {
    const step = spec.step ?? (spec.type === 'INT' ? 1 : 0.1);
    const num = local == null || local === '' ? NaN : Number(local);
    const shown = Number.isFinite(num) ? num : (spec.min ?? 0);
    const coerce = (v: string) => parseNumericWidgetValue(v, spec.type);
    if (spec.display === 'slider' && (!optional || typeof spec.default === 'number') && typeof spec.min === 'number' && typeof spec.max === 'number') {
      return field(<>
        <input
          type="range"
          className={look.control}
          min={spec.min}
          max={spec.max}
          step={step}
          value={shown}
          onChange={e => change(coerce(e.target.value))}
          onPointerUp={e => commit(coerce(e.currentTarget.value))}
          onBlur={e => commit(coerce(e.target.value))}
          onKeyDown={revertOnEscape}
        />
        <output className={look.value}>{shown}</output>
      </>, look.slider);
    }
    return field(
      <input
        type="number"
        className={look.control}
        min={spec.min}
        max={spec.max}
        step={step}
        value={Number.isFinite(num) ? num : ''}
        placeholder={optional ? 'Use tool default' : undefined}
        onChange={e => change(coerce(e.target.value))}
        onBlur={e => commit(coerce(e.target.value))}
        onKeyDown={revertOnEscape}
      />,
    );
  }

  if (spec.type === 'JSON') {
    return field(
      <textarea
        className={look.control}
        value={formatJsonWidgetValue(local)}
        onChange={e => change(e.target.value)}
        onKeyDown={revertOnEscape}
        onBlur={e => {
          if (!edited.current) {
            e.target.setCustomValidity('');
            return;
          }
          try {
            commit(optional && !e.target.value.trim() ? undefined : parseJsonWidgetValue(e.target.value));
            e.target.setCustomValidity('');
          } catch {
            e.target.setCustomValidity('Enter valid JSON.');
            e.target.reportValidity();
          }
        }}
      />,
      undefined,
      spec.tooltip || spec.description || label,
    );
  }

  if (isColorParam(pKey, spec)) {
    return field(
      <input
        type="color"
        className={look.control}
        value={toHexColor(local)}
        onChange={e => change(e.target.value)}
        onBlur={e => commit(e.target.value)}
        onKeyDown={revertOnEscape}
      />,
      look.color,
    );
  }

  // Multiline strings need a textarea: text inputs strip line breaks even when
  // the user only focuses the field.
  const stringProps = {
    className: look.control,
    value: String(local ?? ''),
    onChange: (e: ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => change(e.target.value),
    onBlur: (e: FocusEvent<HTMLInputElement | HTMLTextAreaElement>) =>
      commit(optional && spec.default !== '' && e.target.value === '' ? undefined : e.target.value),
    onKeyDown: revertOnEscape,
  };
  return field(
    spec.multiline ? <textarea {...stringProps} rows={3} /> : <input type="text" {...stringProps} />,
    undefined,
    spec.tooltip || spec.description || label,
  );
}
