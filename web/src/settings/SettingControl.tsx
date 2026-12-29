import { useState } from 'react';
import type { KeyboardEvent, ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { Switch } from '../components/ui/Switch';
import type { NumberSetting, SelectSetting, SettingRow, SettingRowDefinition, StringSetting } from './settingRows';
import { useSetting } from './store';
import '../i18n/locales/en-surfaces/settings';

export const settingLabelId = (key: string) => `setting-label-${key}`;
export const settingDescriptionId = (key: string) => `setting-desc-${key}`;

/** The label, description and control slot every Settings row shares. */
export function SettingRowFrame({ row, description, children }: {
  row: SettingRowDefinition;
  /** Replaces the schema description, for rows whose text depends on live state. */
  description?: string;
  children: ReactNode;
}) {
  const { t } = useTranslation();
  const text = description ?? (row.descriptionKey ? t(row.descriptionKey) : '');
  return (
    <div className="setting-row">
      <div>
        <div className="setting-label" id={settingLabelId(row.key)}>{t(row.labelKey)}</div>
        {text && <div className="setting-desc" id={settingDescriptionId(row.key)}>{text}</div>}
      </div>
      <div className="setting-control">{children}</div>
    </div>
  );
}

function labelling(row: SettingRowDefinition) {
  return {
    'aria-labelledby': settingLabelId(row.key),
    'aria-describedby': row.descriptionKey ? settingDescriptionId(row.key) : undefined,
  };
}

type RowOfType<T extends SettingRow['type']> = Extract<SettingRow, { type: T }>;

function BooleanControl({ row }: { row: RowOfType<'boolean'> }) {
  const [checked, setChecked] = useSetting(row.key);
  return (
    <Switch
      checked={checked}
      onChange={setChecked}
      labelledBy={settingLabelId(row.key)}
      describedBy={row.descriptionKey ? settingDescriptionId(row.key) : undefined}
    />
  );
}

function clamp(value: number, min = -Infinity, max = Infinity) {
  return Math.min(max, Math.max(min, value));
}

/** Text typed into a field, applied on blur or Enter and dropped on Escape. */
function useDraft(commit: (text: string) => void) {
  const [draft, setDraft] = useState<string | null>(null);
  const apply = () => {
    if (draft === null) return;
    commit(draft);
    setDraft(null);
  };
  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === 'Enter') apply();
  };
  // Capture phase: the dialog's own Escape listener sits on an ancestor and
  // would close the dialog before a bubbling handler here ever ran.
  const onKeyDownCapture = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === 'Escape' && draft !== null) {
      // Revert this field only; the dialog stays open.
      event.stopPropagation();
      setDraft(null);
    }
  };
  return { draft, setDraft, apply, onKeyDown, onKeyDownCapture };
}

function NumberControl({ row: entry }: { row: RowOfType<'number'> }) {
  const [value, setValue] = useSetting(entry.key);
  // Widened so the optional bounds read the same on every number row.
  const row: SettingRowDefinition & NumberSetting = entry;
  const scale = row.displayScale ?? 1;
  const shown = Math.round((value / scale) * 1000) / 1000;
  const store = (displayed: number) => setValue(clamp(displayed, row.min, row.max) * scale);
  const { draft, setDraft, apply, onKeyDown, onKeyDownCapture } = useDraft(text => {
    const parsed = text.trim() === '' ? NaN : Number(text);
    // An emptied or unreadable field keeps the stored value.
    if (Number.isFinite(parsed)) store(parsed);
  });
  if (row.control === 'slider') {
    return (
      <input
        type="range"
        min={row.min}
        max={row.max}
        step={row.step}
        value={shown}
        onChange={event => store(Number(event.target.value))}
        {...labelling(row)}
      />
    );
  }
  return (
    <input
      type="number"
      className="text-input setting-number"
      min={row.min}
      max={row.max}
      step={row.step}
      value={draft ?? String(shown)}
      onChange={event => setDraft(event.target.value)}
      onBlur={apply}
      onKeyDown={onKeyDown}
      onKeyDownCapture={onKeyDownCapture}
      {...labelling(row)}
    />
  );
}

function StringControl({ row: entry }: { row: RowOfType<'string'> }) {
  const { t } = useTranslation();
  const [value, setValue] = useSetting(entry.key);
  const row: SettingRowDefinition & StringSetting = entry;
  const { draft, setDraft, apply, onKeyDown, onKeyDownCapture } = useDraft(setValue);
  return (
    <input
      type="text"
      className="text-input"
      value={draft ?? value}
      placeholder={row.placeholderKey ? t(row.placeholderKey) : undefined}
      onChange={event => setDraft(event.target.value)}
      onBlur={apply}
      onKeyDown={onKeyDown}
      onKeyDownCapture={onKeyDownCapture}
      {...labelling(row)}
    />
  );
}

function SelectControl({ row: entry }: { row: RowOfType<'select'> }) {
  const { t } = useTranslation();
  const [value, setValue] = useSetting(entry.key);
  const row: SettingRowDefinition & SelectSetting = entry;
  return (
    <select className="select-input" value={value} onChange={event => setValue(event.target.value)} {...labelling(row)}>
      {row.options.map(option => (
        <option key={option.value} value={option.value}>{option.labelKey ? t(option.labelKey) : option.label}</option>
      ))}
    </select>
  );
}

/**
 * The stored value never comes back to the browser: the row shows whether one
 * is saved, takes a new one on blur or Enter, and can remove it.
 */
function SecretControl({ row }: { row: RowOfType<'secret'> }) {
  const { t } = useTranslation();
  const [status, setSecret] = useSetting(row.key);
  const isSet = status !== '';
  const { draft, setDraft, apply, onKeyDown, onKeyDownCapture } = useDraft(text => {
    if (text.trim()) setSecret(text.trim());
  });
  return (
    <>
      <span className={isSet ? 'setting-secret-status set' : 'setting-secret-status'}>
        {t(isSet ? 'settings.secret.saved' : 'settings.secret.notSet')}
      </span>
      <input
        type="password"
        className="text-input"
        autoComplete="new-password"
        value={draft ?? ''}
        placeholder={isSet ? t('settings.secret.replacePlaceholder') : row.placeholderKey ? t(row.placeholderKey) : undefined}
        onChange={event => setDraft(event.target.value)}
        onBlur={apply}
        onKeyDown={onKeyDown}
        onKeyDownCapture={onKeyDownCapture}
        {...labelling(row)}
      />
      {isSet && (
        <button type="button" className="btn btn-sm btn-ghost" onClick={() => setSecret('')}>
          {t('common.clear')}
        </button>
      )}
    </>
  );
}

/** One generated Settings row for a stored setting. */
export default function SettingControl({ row }: { row: SettingRow }) {
  let control: ReactNode = null;
  switch (row.type) {
    case 'boolean': control = <BooleanControl row={row} />; break;
    case 'number': control = <NumberControl row={row} />; break;
    case 'string': control = <StringControl row={row} />; break;
    case 'select': control = <SelectControl row={row} />; break;
    case 'secret': control = <SecretControl row={row} />; break;
    case 'custom': return null;
  }
  return <SettingRowFrame row={row}>{control}</SettingRowFrame>;
}
