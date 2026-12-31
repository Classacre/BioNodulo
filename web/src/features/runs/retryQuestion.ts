// The question before Retry. Retry repeats a run with the workflow and the
// settings that run had, which is not what somebody expects who has corrected
// a field in between: it would fail once more for the same reason. So the
// person is asked when what is open now is not what the run ran. That need not
// be anybody's edit: a row of a sample sheet is stored with its sample's values
// in the steps. Loaded with the first press of Retry.

import { apiGet } from '../../api/client';
import i18n from '../../i18n';
import '../../i18n/locales/en-surfaces/retryQuestion';
import '../../i18n/locales/en-surfaces/versions';
import { choiceDialog } from '../../state/dialogs';
import { logError } from '../../state/logging';
import type { ObjectInfo, RunRecord, Workflow } from '../../types';
import { formatRunTime, runStartTime, runTitle } from '../../utils/runDisplay';
import { whatDiffers, withVersion } from '../versions/versionContent';
import { type OpenWorkflow } from '../workflow/openWorkflow';
import { stableJson } from '../../utils/stableJson';
import { runContentKey } from './foreignContent';

/** How many of the differences the question names. */
const NAMED_DIFFERENCES = 5;

/**
 * What the person wants: the run as it was, the open workflow as it is now, or
 * neither. `targetNodes`: the steps to run of it, when the run was of a selection.
 */
export type RetryAnswer = 'repeat' | { now: true; targetNodes?: string[] } | null;

/** What the engine keeps of a run. A run that was cut off, or could not be planned, has no metadata. */
interface StoredRun {
  workflow?: Record<string, unknown>;
  result?: { metadata?: { target_nodes?: unknown } } | null;
}

/** The steps, links and workflow parameters that are not as the run had them, by name. No value is named: one can be a password. */
function differences(then: OpenWorkflow, now: OpenWorkflow, objectInfo: ObjectInfo): string[] {
  const words = { title: '', look: '', type: i18n.t('versions.diff.type'), muted: i18n.t('versions.diff.muted'), inside: i18n.t('versions.diff.inside') };
  const { added, removed, changed, addedLinks, removedLinks, parameters } = whatDiffers(then, now, objectInfo, words);
  return [
    ...changed.map(node => ({ node: node.titleNow ?? node.title, settings: node.settings.filter(Boolean) }))
      .filter(({ settings }) => settings.length > 0)
      .map(({ node, settings }) => `${node}: ${settings.join(', ')}`),
    ...added.map(({ title }) => `${i18n.t('versions.diff.addedNode')}: ${title}`),
    ...removed.map(({ title }) => `${i18n.t('versions.diff.removedNode')}: ${title}`),
    ...addedLinks.map(link => `${i18n.t('versions.diff.addedLink')}: ${link}`),
    ...removedLinks.map(link => `${i18n.t('versions.diff.removedLink')}: ${link}`),
    ...parameters,
  ];
}

/** Whether a run of the one does what a run of the other does; their names, notes and the places of their steps say nothing about it. */
function runTheSame(then: OpenWorkflow, now: OpenWorkflow): boolean {
  return runContentKey({ ...then, id: now.id }) === runContentKey(now)
    && stableJson(then.parameters ?? []) === stableJson(now.parameters ?? []);
}

/**
 * What to do with a press of Retry on `run` while `workflow` is open. Nobody
 * is asked when the open workflow is what the run ran, when nothing is open,
 * and when what the run ran cannot be read: the engine then says why it
 * cannot be repeated.
 */
export async function askBeforeRetry(run: RunRecord, workflow: Workflow, objectInfo: ObjectInfo): Promise<RetryAnswer> {
  if (workflow.nodes.length === 0) return 'repeat';
  let stored: StoredRun | undefined;
  try {
    stored = await apiGet<StoredRun>(`/api/runs/${encodeURIComponent(run.run_id)}`);
  } catch (err) {
    logError('app.run.retryQuestion', err);
  }
  const held = stored?.workflow;
  if (!held || typeof held !== 'object') return 'repeat';
  const now = workflow as OpenWorkflow;
  const then = withVersion(now, held).workflow;
  if (runTheSame(then, now)) return 'repeat';

  const repeat = { value: 'repeat' as const, label: i18n.t('retryQuestion.repeat') };
  if (run.workflow_id !== workflow.id) {
    const started = runStartTime(run);
    const values = {
      name: run.workflow_name || i18n.t('console.untitledWorkflow'),
      open: workflow.name || i18n.t('console.untitledWorkflow'),
      time: started ? formatRunTime(started, i18n.language) : '',
    };
    return choiceDialog<'repeat'>({
      title: i18n.t('retryQuestion.otherTitle'),
      message: i18n.t('retryQuestion.otherMessage', values),
      choices: [{ ...repeat, primary: true }],
    });
  }
  const found = differences(then, now, objectInfo);
  const named = found.slice(0, NAMED_DIFFERENCES);
  if (found.length > named.length) named.push(i18n.t('retryQuestion.more', { count: found.length - named.length }));
  const text = [i18n.t('retryQuestion.differsMessage', { run: runTitle(run, i18n.t, i18n.language) })];
  if (named.length > 0) text.push(`${i18n.t('retryQuestion.different')} ${named.join('; ')}.`);

  // A run of a selection stores the whole workflow, and beside it the steps it was for.
  const stated = stored?.result?.metadata?.target_nodes;
  const selected = Array.isArray(stated) ? stated.map(String) : [];
  const targetNodes = selected.filter(id => now.nodes.some(node => node.id === id));
  const selectionGone = selected.length > 0 && targetNodes.length === 0;
  if (selectionGone) text.push(i18n.t('retryQuestion.selectionGone'));
  else if (selected.length > 0) text.push(i18n.t('retryQuestion.selection'));
  else if (!Array.isArray(stated)) text.push(i18n.t('retryQuestion.whole'));

  // A sheet's row carries its sample's name: the open workflow does not have that sample's values.
  const ofAnotherName = typeof held.name === 'string' && held.name !== workflow.name;

  const answer = await choiceDialog<'repeat' | 'now'>({
    title: i18n.t('retryQuestion.differsTitle'),
    message: text.join(' '),
    choices: selectionGone
      ? [{ ...repeat, primary: true }]
      : [{ ...repeat, primary: ofAnotherName }, { value: 'now', label: i18n.t('retryQuestion.now'), primary: !ofAnotherName }],
  });
  if (answer !== 'now') return answer;
  return selected.length > 0 ? { now: true, targetNodes } : { now: true };
}
