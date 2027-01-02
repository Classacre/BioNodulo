// What an entry of the audit log says, in plain words: one line for each thing
// that was done. A line names steps and settings as the canvas shows them. The
// dialog draws a step it can go to as a button; the CSV takes the same words.

import type { TFunction } from 'i18next';
import '../../i18n/locales/en-surfaces/auditLog';
import '../../i18n/locales/en-surfaces/versions';
import type { ObjectInfo } from '../../types';
import { paramLabel } from '../../utils/paramLabels';
import type { ShownEntry, WorkflowAuditEntry } from './auditEntries';
import { isEmpty, type StepRef } from './workflowChanges';

/** A sentence of the group auditLog, with the steps and the settings that stand in it. */
export interface Line {
  key: string;
  steps?: StepRef[];
  settings?: string[];
  /** What else the sentence holds. */
  values?: Record<string, string | number>;
}

/** Null for an edit, which says itself what it did. */
const DONE: Record<WorkflowAuditEntry['action'], string | null> = {
  create: 'auditLog.created',
  update: null,
  version_save: 'auditLog.versionSaved',
  version_restore: 'auditLog.versionRestored',
  version_delete: 'auditLog.versionDeleted',
  run_submit: 'auditLog.runStarted',
  run_cancel: 'auditLog.runCancelled',
  run_continue: 'auditLog.runContinued',
};

/** The title the person gave the step, else what the catalogue calls it. */
export function stepName({ type, title }: StepRef, objectInfo: ObjectInfo, t: TFunction): string {
  if (title) return title;
  if (type === 'group') return t('auditLog.frame');
  if (type === 'subgraph') return t('canvas.subgraphFallbackName');
  return objectInfo[type]?.display_name || type || t('auditLog.step');
}

export function linesOf({ action, changes, movedAgain, sheetRows }: ShownEntry, objectInfo: ObjectInfo, t: TFunction): Line[] {
  const done = sheetRows === undefined ? DONE[action] : sheetRows === null ? 'auditLog.sheetRanPart'
    : sheetRows > 0 ? 'auditLog.sheetRan' : 'auditLog.sheetPrepared';
  const lines: Line[] = done ? [{ key: done, ...(sheetRows && { values: { count: sheetRows } }) }] : [];
  if (!changes) return done ? lines : [{ key: 'auditLog.noDetails' }];
  // Several saves in a row that took each other back.
  if (isEmpty(changes)) return done ? lines : [{ key: 'auditLog.nothingLeft' }];

  if (changes.added.length > 0) lines.push({ key: 'auditLog.added', steps: changes.added });
  if (changes.removed.length > 0) lines.push({ key: 'auditLog.removed', steps: changes.removed });
  for (const { params, renamed, state, ...step } of changes.changed) {
    const inputs = { ...objectInfo[step.type]?.input_types?.required, ...objectInfo[step.type]?.input_types?.optional };
    const settings = params.map(param => (
      param === 'workflow' && step.type === 'subgraph' ? t('versions.diff.inside') : paramLabel(param, inputs[param])));
    if (settings.length > 0) lines.push({ key: 'auditLog.changed', steps: [step], settings });
    if (renamed) {
      lines.push({
        // The name of a file is left out of the log: the step may have a title all the same.
        key: step.title ? 'auditLog.titled' : step.type === 'input_file' ? 'auditLog.retitled' : 'auditLog.untitled', steps: [step],
        values: { type: stepName({ id: step.id, type: step.type }, objectInfo, t) },
      });
    }
    if (state) lines.push({ key: 'auditLog.onOrOff', steps: [step] });
  }
  if (changes.linksAdded > 0) lines.push({ key: 'auditLog.linked', values: { count: changes.linksAdded } });
  if (changes.linksRemoved > 0) lines.push({ key: 'auditLog.unlinked', values: { count: changes.linksRemoved } });
  if (changes.moved > 0) lines.push(movedAgain ? { key: 'auditLog.movedSome' } : { key: 'auditLog.moved', values: { count: changes.moved } });
  if (changes.renamed) lines.push({ key: 'auditLog.renamed' });
  if (changes.described) lines.push({ key: 'auditLog.described' });
  if (changes.other) lines.push({ key: 'auditLog.other' });
  if (changes.more) lines.push({ key: 'auditLog.notListed', values: { count: changes.more } });
  return lines;
}

/** What a reader has to know of an entry besides what was done. */
export function notesOf({ notes }: ShownEntry): string[] {
  return [...(notes.includes('converted') ? ['auditLog.converted'] : []), ...(notes.includes('others') ? ['auditLog.ofOthersToo'] : [])];
}

/** The names the AI apps have; one that only says it is an AI app is called so in the person's language. */
export function appName(app: string | null, t: TFunction): string {
  if (app === null) return t('auditLog.ownAssistant');
  return app === 'AI app' ? t('auditLog.aiApp') : app;
}

export function whoName({ person, mine, notes, trigger }: WorkflowAuditEntry, t: TFunction): string {
  if (trigger) return t('auditLog.trigger');
  const name = person ?? t(mine ? 'auditLog.you' : 'auditLog.somebody');
  return notes.includes('others') ? t('auditLog.withOthers', { name }) : name;
}

/** A cell that a spreadsheet takes for text: a title is anybody's, and "=" at its start would be a formula. */
const cell = (text: string) => `"${(/^[=+\-@\t\r]/.test(text) ? `'${text}` : text).replace(/"/g, '""')}"`;

export function toCsv(entries: readonly ShownEntry[], objectInfo: ObjectInfo, t: TFunction, language: string): string {
  const list = new Intl.ListFormat(language);
  const rows = entries.map(entry => [
    entry.at, whoName(entry, t), entry.app ?? '', entry.assistant ? appName(entry.app, t) : '',
    [...linesOf(entry, objectInfo, t).map(({ key, steps = [], settings = [], values }) => t(key, {
      ...values, steps: list.format(steps.map(step => stepName(step, objectInfo, t))), settings: list.format(settings),
    })), ...notesOf(entry).map(key => t(key))].join('; '),
    entry.runId ?? '',
  ]);
  const head = ['time', 'person', 'app', 'ai', 'what', 'run'].map(name => t(`auditLog.columns.${name}`));
  return [head, ...rows].map(row => row.map(cell).join(',')).join('\r\n');
}
