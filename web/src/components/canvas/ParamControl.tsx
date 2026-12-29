// One parameter's control, chosen from its spec: a checkbox or a three-way
// choice for booleans, a select for options (a text field where they do not
// hold: options_when), a slider or number field, a JSON box, a colour swatch,
// a file path with Browse, a text field or a multiline box. The node body and
// the inspector render the same control, so a value is parsed and committed
// the same way wherever it is edited.
//
// An input that takes several values has a box that takes one on each line and
// grows with them (validateSeveral says what its text is; several files are
// always kept as a list of paths, to which Browse and a drop add), or, where it
// has choices, a select in which a choice is added by picking it and taken away
// by picking it again. Both say so: under the control in the inspector, and over
// the next row while the control has the focus on the node.
//
// Typed values (text, numbers, sliders, colours, JSON) are edited as local
// state and committed on blur, Enter or slider release, so a keystroke never
// rebuilds the workflow; toggles and choices commit at once. Only a real edit
// commits: focusing and leaving a field must not write a default the node does
// not store. A number or JSON text that does not parse stays as typed, with a
// message under the field, and nothing is committed until it is fixed. An
// empty required text, path or number field says "Required" as its
// placeholder, unless the step declares that the text may be empty
// (`may_be_empty`), an open required choice says "Choose a value", and once an
// edit has left one empty it has the red edge of a field in error
// (requiredParamUnset; blanks are no value but in a typed text, where a space
// can be a separator or a pattern).
//
// What is typed into an input marked `password` (its node says so, or its name
// does: nodes/node_info.py) is hidden until "Show" is pressed, on the node and
// in the inspector each for itself. The value is stored and sent as any other.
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
import { useId, useState, type ChangeEvent, type FocusEvent, type KeyboardEvent, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import type { InputSpec } from '../../types';
import { gathersLinks } from '../../utils/inputLinks';
import {
  choiceText, chosenValue, formatJsonWidgetValue, isColorParam, namesIn, parseJsonWidgetValue, parseNumericWidgetValue, takesLines, toHexColor,
} from '../../utils/nodeLayout';
import { paramLabel } from '../../utils/paramLabels';
import { isBlankValue, LEFT_OUT, requiredParamUnset, severalText, stepNumber, validateNumber, validateSeveral } from '../../utils/paramValidation';
import FileParamControl, { isFileParamSpec, typedPath, typedPaths } from './FileParamControl';
import { labelOnOwnRow, useParamField } from './paramField';
import SecretField from './SecretField';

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
  /** A box that takes one value on each line. */
  lines: string;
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
    lines: 'bio-widget-lines',
  },
  inspector: {
    field: 'inspector-field',
    label: 'inspector-param-label',
    bool: 'is-bool',
    slider: 'is-slider',
    color: 'is-color',
    block: 'is-block',
    lines: 'is-lines',
  },
};

/** The entry of a select for several choices that shows the ones held. */
const HELD = '__held__';

/** The choices an input that takes several holds. An older workflow can hold one text: one name, or names between commas. */
function heldChoices(spec: InputSpec, value: unknown): unknown[] {
  if (Array.isArray(value)) return value;
  if (isBlankValue(value)) return [];
  return chosenValue(spec, String(value)) === undefined ? namesIn(String(value)) : [value];
}

const isAddress = (path: string) => path.includes('://');

/**
 * The files of a field for several once `path` was chosen or dropped. It joins
 * those that are there, but takes the place of the addresses of a template's
 * example, which are no mate of a person's own file. Reads are one file or a
 * pair: with two there, a further one begins anew.
 */
function withPicked(paths: string[], path: string, spec: InputSpec): string[] {
  if (paths.includes(path)) return paths;
  const own = paths.filter(known => !isAddress(known));
  return spec.type === 'FASTQ_LIST' && own.length >= 2 ? [path] : [...own, path];
}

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
  const hintId = useId();
  // Taken out by an export: the field is empty and asks again, dots would look like a password.
  const leftOut = Boolean(spec.password) && value === LEFT_OUT;
  const external = leftOut ? '' : value ?? spec.default;
  const choices = !freeText && Array.isArray(spec.options) ? spec.options : [];
  const isNumberField = (spec.type === 'INT' || spec.type === 'FLOAT') && choices.length === 0;
  const severalChoices = choices.length > 0 && gathersLinks(spec);
  const lines = takesLines(spec) || (freeText && gathersLinks(spec));
  const isPath = isFileParamSpec(spec);
  const secret = Boolean(spec.password) && spec.type !== 'BOOLEAN' && choices.length === 0;
  const [secretShown, setSecretShown] = useState(false);
  const {
    local, setLocal, error, settled, edited, pending, checkedField, change, commit, errorMessage, showError, onFocus, onEscape,
    onEnter, skipBlur,
  } = useParamField({ spec, value, external, asText: isNumberField || lines, onNode: variant === 'node', onCommit });

  const hint = lines ? t('canvas.field.severalValues') : severalChoices ? t('canvas.field.severalChoices') : null;
  const errorNote = error ? <span className="bio-field-error" id={errorId}>{errorMessage(error)}</span>
    : hint ? <span className="bio-field-hint" id={hintId}>{hint}</span> : null;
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
        {!secret ? control : (
          <SecretField label={label} narrow={variant === 'node'} shown={secretShown} onShow={setSecretShown}>{control}</SecretField>
        )}
      </label>
      {errorNote}
    </>
  );
  // An emptied number goes back to the default; emptied text is stored empty.
  const typed = isNumberField && isBlankValue(local) ? undefined : local;
  // The step says which of its texts may stay empty (a filter compares with
  // nothing), the default does not. Issues has the same rule (graphChecks.ts).
  const markRequired = !optional && !spec.may_be_empty && isBlankValue(spec.default);
  const holdsText = spec.type === 'STRING' && !isPath && Boolean(typed);
  const missing = (leftOut && isBlankValue(typed))
    || (markRequired && settled && !error && !holdsText && requiredParamUnset({ required: true, linked: false, value: typed, spec }));
  const invalidProps = {
    ...(error || missing ? { 'aria-invalid': true } as const : {}),
    ...(error || hint ? { 'aria-describedby': error ? errorId : hintId } : {}),
  };
  const requiredProps = markRequired || leftOut ? { 'aria-required': true, placeholder: t('canvas.field.required') } as const : {};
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
    const held = severalChoices ? heldChoices(spec, external) : [];
    const isHeld = (option: unknown) => held.some(item => String(item) === String(option));
    // An empty list where the default is a longer one was chosen: none of them.
    const heldText = held.length > 0 ? held.map(item => choiceText(spec, item)).join(', ')
      : Array.isArray(value) && severalText(spec.default) !== '' ? t('canvas.field.none') : null;
    // A text stored while any text was a value: shown, so the field does not look unset.
    const other = !severalChoices && spec.options_when && !isBlankValue(String(external ?? '')) && chosenValue(spec, String(external)) === undefined
      ? String(external) : null;
    const choose = (text: string) => {
      const chosen = chosenValue(spec, text);
      // What is no choice (a file, where only names count now) does not stay beside the ones that are.
      const others = held.filter(item => String(item) !== text && chosenValue(spec, String(item)) !== undefined);
      edited.current = true;
      commit(!severalChoices || chosen === undefined ? chosen : isHeld(chosen) ? others : [...others, chosen]);
    };
    // On a closed list an arrow or a letter chooses at once, which would add and
    // remove choices on the way through it: it opens the list instead.
    const onKeyDown = (event: KeyboardEvent<HTMLSelectElement>) => {
      leaveOnEscape(event);
      if (!severalChoices || event.altKey || event.ctrlKey || event.metaKey || !/^(Arrow(Up|Down)|Page(Up|Down)|Home|End|\S)$/.test(event.key)) return;
      event.preventDefault();
      try {
        event.currentTarget.showPicker();
      } catch {
        // A browser without it, or the editor in a frame of another site: Space and Enter open the list.
      }
    };
    return field(
      <select
        className={look.control}
        value={!severalChoices ? String(external ?? '') : heldText === null ? '' : HELD}
        {...(markRequired ? { 'aria-required': true } : {})}
        {...invalidProps}
        onKeyDown={onKeyDown}
        onChange={e => choose(e.target.value)}
      >
        {!choices.includes('') && (
          <option value="">{optional ? t('canvas.field.useToolDefault') : t('canvas.field.chooseValue')}</option>
        )}
        {heldText !== null && <option value={HELD} hidden>{heldText}</option>}
        {other !== null && <option value={other}>{other}</option>}
        {choices.map(opt => <option key={opt} value={opt}>{`${isHeld(opt) ? '\u2713 ' : ''}${choiceText(spec, opt)}`}</option>)}
      </select>,
    );
  }

  // A path field with its Browse button, which on the node stands beside the path.
  const pathField = (control: ReactNode, several: string | undefined, onPick: (path: string) => void) => field(
    <FileParamControl spec={spec} label={label} onPick={onPick}>{control}</FileParamControl>,
    [variant === 'node' ? 'bio-widget-file' : ownRow, several].filter(Boolean).join(' '),
  );
  const pick = (path: string, next: unknown) => {
    setLocal(path);
    edited.current = true;
    commit(next);
  };

  if (lines) {
    const paths = Boolean(spec.brings_in);
    const read = (text: string) => (paths ? { value: typedPaths(text) } : validateSeveral(text, spec));
    // Checks the text, shows why it is no value, and commits it when it is one.
    const settle = (target: HTMLTextAreaElement) => {
      const check = read(target.value);
      if ('error' in check) return showError(target, check.error);
      let next: unknown = check.value;
      // Beside names to choose from, commas separate as well, as in the bulk edit.
      if (freeText && typeof next === 'string') next = isBlankValue(next) ? undefined : namesIn(next);
      else if (next === '' && optional && spec.default !== '') next = undefined;
      showError(target, null);
      // Without the empty lines, which the stored value does not have.
      setLocal(severalText(next ?? spec.default, paths));
      commit(next);
    };
    const box = (
      <textarea
        ref={checkedField}
        className={look.control}
        rows={String(local ?? '').split('\n').length}
        wrap="off"
        spellCheck={false}
        value={String(local ?? '')}
        placeholder={isNumberField && optional ? t('canvas.field.useToolDefault') : undefined}
        {...requiredProps}
        {...invalidProps}
        onChange={e => {
          change(e.target.value);
          if (error) {
            const check = read(e.target.value);
            showError(e.target, 'error' in check ? check.error : null);
          }
        }}
        onFocus={onFocus}
        onBlur={e => { if (!skipBlur() && edited.current) settle(e.target); }}
        onKeyDown={e => { if (e.key === 'Escape') onEscape(e); }}
      />
    );
    if (!paths) return field(box, look.lines);
    return pathField(box, look.lines, path => {
      const all = withPicked(typedPaths(String(local ?? '')) || [], path, spec);
      pick(all.join('\n'), all);
    });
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
    const text = isPath ? typedPath(target.value) : target.value;
    // Shown without its quotes also where the stored path is the same one.
    if (text !== target.value) setLocal(text);
    return optional && spec.default !== '' && text === '' ? undefined : text;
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
  // "new-password", as in Settings: with "off" a browser still fills in the password it saved for this site.
  const input = (
    <input
      type={secret && !secretShown ? 'password' : 'text'}
      autoComplete={secret ? 'new-password' : undefined}
      aria-label={secret ? label : undefined}
      {...stringProps}
      onKeyDown={e => {
        if (e.key === 'Escape') onEscape(e);
        else if (e.key === 'Enter') onEnter(e, () => { commit(textValue(e.currentTarget)); return true; });
      }}
    />
  );
  return isPath ? pathField(input, undefined, path => pick(path, path)) : field(input);
}
