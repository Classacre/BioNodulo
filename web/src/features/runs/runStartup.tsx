// The start of a cloud run, from the press of Run to the worker's first report,
// step by step as the website records it (`startup` of GET /api/runs/{id}): the
// words of every step for the console, the run card and the run's status
// message, and how long the start took. Every sentence about the start is made
// here, from en-surfaces/runStartup.ts. Loaded with the first followed run or
// the Runs panel, not at start-up.

import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import { getNotificationsSnapshot, subscribeNotifications, toast } from '../../state/notifications';
import { isActiveRun, useRuns } from '../../state/runs';
import type { LogEntry, RunRecord, RunStartup, RunStartupStep } from '../../types';
import { formatDuration } from '../../utils/runTime';
import { Elapsed } from '../runFeedback/NodeRunBadge';
import { runToastId } from '../runFeedback/runFeedback';
import '../../i18n/locales/en-surfaces/runStartup';

/** How the website marks the lines of the run's log text that say the same as a step. */
export const STARTUP_LINE_PREFIX = '[start-up] ';

const CODES: ReadonlySet<unknown> = new Set<RunStartupStep['code']>([
  'sent', 'looking', 'trying', 'waiting', 'machine', 'image', 'image_ready', 'guard', 'worker', 'lost', 'started',
]);
const PROVIDERS = new Map<unknown, string>([['oci', 'Oracle Cloud'], ['aws', 'AWS']]);
/** The steps of the search for a machine. */
const SEARCH: ReadonlySet<RunStartupStep['code']> = new Set(['looking', 'trying', 'waiting']);
/** The website charges no more of a start than this (MAX_START_SECONDS in its lib/jobs/startup-record.ts); `tookCapped` names it in minutes. */
const MOST_CHARGED_SECONDS = 600;

/**
 * The start as an answer that came just now tells it, with the steps this editor
 * knows; undefined without one, as from a website older than they are. Only an
 * answer with `chargedSeconds` is about a run whose search is free: a run from
 * before that rule is charged for it in part.
 */
export function readStartup(value: unknown): RunStartup | undefined {
  const { steps: raw, waited, now, chargedSeconds } = (value ?? {}) as Partial<Record<'steps' | 'waited' | 'now' | 'chargedSeconds', unknown>>;
  const steps = (Array.isArray(raw) ? raw : []).filter((step): step is RunStartupStep => (
    CODES.has(step?.code) && Number.isFinite(Date.parse(step.at))
  )).map(step => (typeof chargedSeconds === 'number' && SEARCH.has(step.code) ? { ...step, charged: false } : step));
  if (steps.length === 0) return undefined;
  const clockAhead = Date.now() - Date.parse(String(now));
  return {
    steps,
    ...(typeof waited === 'number' && waited > 0 ? { waited } : {}),
    ...(Number.isFinite(clockAhead) ? { clockAhead } : {}),
  };
}

/**
 * The step a run is at that waits for its machine: until the worker on it has
 * reported. A run that goes on after Continue, or after its machine was lost,
 * is running and waits all the same.
 */
export function presentStep(run: Pick<RunRecord, 'status' | 'startup'>): RunStartupStep | undefined {
  const last = run.startup?.steps.slice(-1)[0];
  return isActiveRun(run) && last?.code !== 'started' ? last : undefined;
}

/** What a step says, in the person's language, and whether it costs something, as far as the website says that. */
export function startupStepText(step: RunStartupStep, t: TFunction, locale?: string): string {
  const { charged } = step;
  const searching = (text: string) => (charged === false ? `${text} ${t('runStartup.searchFree')}` : text);
  const looking = () => t(charged === false ? 'runStartup.lookingFree' : 'runStartup.looking');
  const provider = PROVIDERS.get(step.provider);
  const place = provider && (step.region ? `${provider}, ${step.region}` : provider);
  const time = typeof step.seconds === 'number' && step.seconds >= 0 ? formatDuration(step.seconds * 1000, locale) : undefined;
  switch (step.code) {
    case 'sent':
      return t('runStartup.sent');
    case 'looking':
      return looking();
    case 'trying':
      return place ? searching(t('runStartup.trying', { place })) : looking();
    case 'waiting':
      return searching(t('runStartup.waiting'));
    case 'machine': {
      const which = step.again ? 'newMachine' : step.another ? 'anotherMachine' : 'machine';
      return [
        place ? t(`runStartup.${which}At`, { place }) : t(`runStartup.${which}`),
        ...(time ? [t('runStartup.startedAgo', { time })] : []),
        ...(charged === undefined ? [] : [t(charged ? 'runStartup.startCharged' : 'runStartup.startFree')]),
      ].join(' ');
    }
    case 'image':
      return t('runStartup.image');
    case 'image_ready':
      return time ? t('runStartup.imageReadyIn', { time }) : t('runStartup.imageReady');
    case 'guard':
      return t('runStartup.guard');
    case 'worker':
      return t('runStartup.worker');
    case 'lost':
      return t(charged === false ? 'runStartup.lostFree' : 'runStartup.lost');
    case 'started': {
      const begins = t(step.again ? 'runStartup.goesOn' : 'runStartup.started');
      // A run that goes on from before this rule says nothing about its wait.
      if (charged === undefined) return time && !step.again ? `${begins} ${t('runStartup.tookTime', { time })}` : begins;
      if (!charged) return `${begins} ${t(step.again ? 'runStartup.waitFree' : 'runStartup.startFree')}`;
      const took = time && t((step.seconds ?? 0) > MOST_CHARGED_SECONDS ? 'runStartup.tookCapped' : 'runStartup.tookCharged', { time });
      return [begins, took, step.again && t('runStartup.waitFree')].filter(Boolean).join(' ');
    }
  }
}

/**
 * The console with a line for each of `steps` behind the run's last line that is
 * not newer: after a reload the steps of a machine that took over arrive together
 * with lines that are older than they are. The editor's own line about the
 * submission stays in front.
 */
export function withStartupLines(
  lines: readonly LogEntry[], runId: string, steps: readonly RunStartupStep[], t: TFunction, locale?: string,
): LogEntry[] {
  const placed = [...lines];
  for (const step of steps) {
    const at = Date.parse(step.at);
    let place = -1;
    for (const [index, line] of placed.entries()) {
      if (line.run_id !== runId || line.node_id === 'engine') continue;
      if (Date.parse(line.timestamp) <= at) place = index + 1;
      else if (place < 0) place = index;
    }
    placed.splice(place < 0 ? placed.length : place, 0, {
      run_id: runId, node_id: 'cloud', level: 'info', message: startupStepText(step, t, locale), timestamp: step.at,
    });
  }
  return placed;
}

/**
 * The step a waiting cloud run is at, with a clock that runs since it began, by
 * the clock of this computer; nothing for a run that does not wait or whose
 * website names no steps.
 */
export function PresentStep({ run }: { run: RunRecord | undefined }) {
  const { t, i18n } = useTranslation();
  const step = run && presentStep(run);
  return step && (
    <span className="run-startup-step">
      <span>{startupStepText(step, t, i18n.language)}</span>
      <Elapsed since={new Date(Date.parse(step.at) + (run.startup?.clockAhead ?? 0)).toISOString()} />
    </span>
  );
}

/**
 * How long the start and the work of an ended cloud run took, and its wait when
 * it had one; null when the time of the start is not known. Everything from the
 * worker's first report to the end is work or wait. The run's duration would
 * not do: it is never more than 24.8 days, and a wait for Continue can be.
 */
export function startupSummary(run: RunRecord, t: TFunction, locale?: string): string | null {
  const started = run.startup?.steps.find(step => step.code === 'started' && !step.again);
  const waited = (run.startup?.waited ?? 0) * 1000;
  const worked = Date.parse(run.end_time ?? '') - Date.parse(started?.at ?? '') - waited;
  if (typeof started?.seconds !== 'number' || !Number.isFinite(worked)) return null;
  // On a narrow card a line must not end between a number and its unit.
  const whole = (ms: number) => formatDuration(ms, locale).replace(/ /g, '\u00a0');
  const times = { start: whole(started.seconds * 1000), work: whole(Math.max(0, worked)) };
  return waited > 0 ? t('runStartup.summaryWithWait', { ...times, wait: whole(waited) }) : t('runStartup.summary', times);
}

/** The text of a waiting run's status message: its present step above what the message says anyway. */
function StartupMessage({ runId, besides }: { runId: string; besides: ReactNode }) {
  return <><PresentStep run={useRuns().find(run => run.run_id === runId)} />{besides}</>;
}

/**
 * Shows the present step in the run's status message until the returned
 * function is called. The message comes up after the run was submitted and is
 * written again while other runs end, so each change of the messages is looked at.
 */
export function showStepInMessage(runId: string): () => void {
  const id = runToastId(runId);
  let shown: ReactNode;
  const show = () => {
    const message = getNotificationsSnapshot().find(item => item.id === id);
    if (!message || (shown && message.message === shown)) return;
    shown = <StartupMessage runId={runId} besides={message.message} />;
    toast.update(id, { message: shown });
  };
  const stop = subscribeNotifications(show);
  show();
  return stop;
}
