import { useEffect, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import '../../i18n';
import '../../styles/ux/first-run.css';
import { useCommandContext } from '../../commands/context';
import { GESTURES, gestureHowKey, zoomModifierName } from '../../commands/gestures';
import { commandDescription, commandTitle, isCommandVisible, useCommands } from '../../commands/registry';
import { useKeybindings } from '../../hooks/ui';
import { useSetting } from '../../settings/store';
import { COMMAND_GROUP_LABELS, COMMAND_GROUP_ORDER, type CommandGroup } from '../../state/commandPalette';
import {
  eventToKeybinding,
  findKeybindingConflicts,
  formatKeybinding,
  keybindingParts,
  type KeybindingRecord,
} from '../../state/keybindings';
import { Dialog } from './Dialog';
import { useFoundationStyles } from './FoundationStyles';

export interface KeyboardShortcutsModalProps {
  onClose: () => void;
  title?: string;
}

interface ShortcutRow {
  record: KeybindingRecord;
  group: CommandGroup;
  label: string;
  description?: string;
  /** Everything the query is matched against, lower-cased. */
  search: string;
}

function ShortcutKeys({ binding }: { binding: string }) {
  return (
    <span className="bn-ui-kbd-list" aria-label={formatKeybinding(binding)}>
      {keybindingParts(binding).map(part => <kbd key={part}>{part}</kbd>)}
    </span>
  );
}

function ShortcutBindings({ bindings, unassignedLabel }: { bindings: string[]; unassignedLabel: string }) {
  if (bindings.length === 0) return <span>{unassignedLabel}</span>;
  if (bindings.length === 1) return <ShortcutKeys binding={bindings[0]} />;
  return (
    <span style={{ display: 'inline-flex', flexWrap: 'wrap', justifyContent: 'center', gap: 8 }}>
      {bindings.map(binding => <ShortcutKeys binding={binding} key={binding} />)}
    </span>
  );
}

/**
 * The shortcuts editor: every command that exists in this editor, with the
 * keys bound to it. Commands hidden here (host-only ones in the cloud editor)
 * are left out, and so do not count as conflicts either.
 */
export function KeyboardShortcutsModal({ onClose, title }: KeyboardShortcutsModalProps) {
  useFoundationStyles();
  const { t } = useTranslation();
  const commands = useCommands();
  const ctx = useCommandContext();
  const { bindings, resetAll, resetBinding, setBinding } = useKeybindings();
  const [query, setQuery] = useState('');
  const [recordingId, setRecordingId] = useState<string | null>(null);

  const rows = useMemo(() => {
    const recordById = new Map(bindings.map(record => [record.id, record]));
    const result: ShortcutRow[] = [];
    for (const command of commands) {
      const record = recordById.get(command.id);
      if (!record || !isCommandVisible(command, ctx)) continue;
      const label = commandTitle(command, t);
      // The fixed description only: one computed from the open workflow says
      // what the command would act on now, not what the shortcut is for.
      const description = commandDescription(command, t, null);
      result.push({
        record,
        group: command.group,
        label,
        description,
        search: [
          label,
          description,
          t(COMMAND_GROUP_LABELS[command.group]),
          ...record.bindings,
          ...record.bindings.map(formatKeybinding),
        ].filter(Boolean).join(' ').toLowerCase(),
      });
    }
    return result;
  }, [bindings, commands, ctx, t]);

  const conflicts = useMemo(() => findKeybindingConflicts(rows.map(row => row.record)), [rows]);
  const conflictsById = useMemo(() => {
    const byId = new Map<string, string[]>();
    for (const conflict of conflicts) {
      for (const id of conflict.actionIds) {
        const keys = byId.get(id);
        if (keys) keys.push(conflict.binding);
        else byId.set(id, [conflict.binding]);
      }
    }
    return byId;
  }, [conflicts]);

  const groupedRows = useMemo(() => {
    const needle = query.trim().toLowerCase();
    const byGroup = new Map<CommandGroup, ShortcutRow[]>();
    for (const row of rows) {
      if (needle && !row.search.includes(needle)) continue;
      const items = byGroup.get(row.group);
      if (items) items.push(row);
      else byGroup.set(row.group, [row]);
    }
    return COMMAND_GROUP_ORDER
      .map(group => [group, byGroup.get(group) ?? []] as const)
      .filter(([, items]) => items.length > 0);
  }, [query, rows]);

  // Gestures cannot be rebound; they are listed after the commands so the
  // sheet answers "how do I pan" as well as "which key runs".
  const [panOnScroll] = useSetting('bionodulo.canvas.panOnScroll');
  const gestureRows = useMemo(() => {
    const needle = query.trim().toLowerCase();
    return GESTURES
      .map(gesture => ({
        id: gesture.id,
        label: t(gesture.labelKey),
        how: t(gestureHowKey(gesture, panOnScroll), { mod: zoomModifierName() }),
      }))
      .filter(row => !needle || `${row.label} ${row.how}`.toLowerCase().includes(needle));
  }, [panOnScroll, query, t]);

  useEffect(() => {
    if (!recordingId) return;

    const onKeyDown = (event: KeyboardEvent) => {
      event.preventDefault();
      event.stopPropagation();

      if (event.key === 'Escape') {
        setRecordingId(null);
        return;
      }

      if (event.key === 'Backspace' || event.key === 'Delete') {
        setBinding(recordingId, '');
        setRecordingId(null);
        return;
      }

      const binding = eventToKeybinding(event);
      if (!binding) return;
      setBinding(recordingId, binding);
      setRecordingId(null);
    };

    window.addEventListener('keydown', onKeyDown, true);
    return () => window.removeEventListener('keydown', onKeyDown, true);
  }, [recordingId, setBinding]);

  return (
    <Dialog
      title={title ?? t('shortcuts.title')}
      size="lg"
      className="bn-ui-shortcuts"
      onClose={onClose}
      footer={(
        <button className="bn-ui-button bn-ui-button-primary" onClick={onClose} type="button">
          {t('common.done')}
        </button>
      )}
    >
      <div className="bn-ui-shortcuts-tools">
        <input
          aria-label={t('shortcuts.searchLabel')}
          className="bn-ui-shortcuts-search"
          onChange={event => setQuery(event.target.value)}
          placeholder={t('shortcuts.searchPlaceholder')}
          value={query}
        />
        <button className="bn-ui-button" onClick={resetAll} type="button">
          {t('shortcuts.resetAll')}
        </button>
      </div>
      {conflicts.length ? (
        <div className="bn-ui-shortcut-conflict" style={{ marginBottom: 10 }}>
          {t('shortcuts.conflictSummary', { count: conflicts.length })}
        </div>
      ) : null}
      {groupedRows.length || gestureRows.length ? groupedRows.map(([group, items]) => (
        <section className="bn-ui-shortcut-section" key={group}>
          <div className="bn-ui-shortcut-section-title">{t(COMMAND_GROUP_LABELS[group])}</div>
          {items.map(({ record, label, description }) => {
            const conflictKeys = conflictsById.get(record.id);
            return (
              <div className="bn-ui-shortcut-row" key={record.id}>
                <div>
                  <div className="bn-ui-shortcut-label">{label}</div>
                  <div className="bn-ui-shortcut-scope">{t(`shortcuts.scopes.${record.scope}`)}</div>
                  {description ? <div className="bn-ui-shortcut-desc">{description}</div> : null}
                </div>
                <button
                  className="bn-ui-shortcut-input"
                  data-recording={recordingId === record.id}
                  onClick={() => setRecordingId(record.id)}
                  type="button"
                >
                  {recordingId === record.id
                    ? t('shortcuts.recording')
                    : <ShortcutBindings bindings={record.bindings} unassignedLabel={t('shortcuts.unassigned')} />}
                </button>
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'flex-end', gap: 8 }}>
                  {conflictKeys ? (
                    <span className="bn-ui-shortcut-conflict" title={conflictKeys.map(formatKeybinding).join(', ')}>
                      {t('shortcuts.conflict')}
                    </span>
                  ) : null}
                  <button className="bn-ui-button bn-ui-button-ghost" onClick={() => resetBinding(record.id)} type="button">
                    {t('shortcuts.reset')}
                  </button>
                </div>
              </div>
            );
          })}
        </section>
      )) : (
        <div className="bn-ui-empty">{t('shortcuts.empty')}</div>
      )}
      {gestureRows.length > 0 && (
        <section className="bn-ui-shortcut-section bn-ui-gesture-section">
          <div className="bn-ui-shortcut-section-title">{t('shortcuts.gesturesTitle')}</div>
          {gestureRows.map(row => (
            <div className="bn-ui-shortcut-row bn-ui-gesture-row" key={row.id}>
              <div className="bn-ui-shortcut-label">{row.label}</div>
              <div className="bn-ui-gesture-how">{row.how}</div>
            </div>
          ))}
        </section>
      )}
    </Dialog>
  );
}

export default KeyboardShortcutsModal;
