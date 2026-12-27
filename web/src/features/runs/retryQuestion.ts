// The question before Retry. Retry repeats a run with the workflow and the
// settings that run had, which is not what somebody expects who has corrected
// a field in between: it would fail once more for the same reason. So the
// person is asked when what is open now is not what the run ran. Loaded with
// the first press of Retry.

import { apiGet } from '../../api/client';
import i18n from '../../i18n';
import '../../i18n/locales/en-surfaces/retryQuestion';
import '../../i18n/locales/en-surfaces/versions';
import { choiceDialog } from '../../state/dialogs';
import { logError } from '../../state/logging';
import type { ObjectInfo, RunRecord, Workflow } from '../../types';
import { formatRunTime, runStartTime } from '../../utils/runDisplay';
import { whatDiffers, withVersion } from '../versions/versionContent';
import { stableJson, type OpenWorkflow } from '../workflow/openWorkflow';
import { runContentKey } from './foreignContent';

/** How many of the differences the question names. */
const NAMED_DIFFERENCES = 5;

/** What the person wants: the run as it was, the open workflow as it is now, or neither. */
export type RetryAnswer = 'repeat' | 'now' | null;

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
  let held: Record<string, unknown> | undefined;
  try {
    held = (await apiGet<{ workflow?: Record<string, unknown> }>(`/api/runs/${encodeURIComponent(run.run_id)}`)).workflow;
  } catch (err) {
    logError('app.run.retryQuestion', err);
  }
  if (!held || typeof held !== 'object') return 'repeat';
  const now = workflow as OpenWorkflow;
  const then = withVersion(now, held).workflow;
  if (runTheSame(then, now)) return 'repeat';

  const started = runStartTime(run);
  const values = {
    name: run.workflow_name || i18n.t('console.untitledWorkflow'),
    open: workflow.name || i18n.t('console.untitledWorkflow'),
    time: started ? formatRunTime(started, i18n.language) : '',
  };
  const repeat = { value: 'repeat' as const, label: i18n.t('retryQuestion.repeat') };
  if (run.workflow_id !== workflow.id) {
    return choiceDialog<'repeat'>({
      title: i18n.t('retryQuestion.otherTitle'),
      message: i18n.t('retryQuestion.otherMessage', values),
      choices: [{ ...repeat, primary: true }],
    });
  }
  const found = differences(then, now, objectInfo);
  const named = found.slice(0, NAMED_DIFFERENCES);
  if (found.length > named.length) named.push(i18n.t('retryQuestion.more', { count: found.length - named.length }));
  return choiceDialog<'repeat' | 'now'>({
    title: i18n.t('retryQuestion.changedTitle'),
    message: [i18n.t('retryQuestion.changedMessage', values), ...(named.length > 0 ? [`${i18n.t('retryQuestion.changed')} ${named.join('; ')}.`] : [])].join(' '),
    choices: [repeat, { value: 'now', label: i18n.t('retryQuestion.now'), primary: true }],
  });
}
