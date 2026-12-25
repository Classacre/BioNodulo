// The card for a run the assistant proposed. With the code tools off the
// assistant starts no run itself: run_workflow and retry_run answer with a
// proposal, and this card's Run is the person's own Run (the Run command, with
// its checks, saves and messages) or the Runs panel's re-run of a stored run.
// What the assistant's check found is listed for the person to look at; it is
// no promise that the workflow is harmless.
//
// A card can start a run only in the page it arrived in: the proposals that
// arrived since the page loaded are kept here, in memory, and one from an
// earlier page (a saved chat) is shown as past. Each starts at most one press.
// One workflow (its tab, not its name) has at most one card that can start a
// run: a newer proposal for it replaces the older one.
//
// A press and its outcome live here, not in the card or the chat, because
// either may be unmounted while the press is under way: a card drawn again
// reads where the press stands, and a decision reaches the chat that holds the
// proposal when it is mounted, or that chat's saved copy when it is not.

import { useId, useSyncExternalStore } from 'react';
import { useTranslation } from 'react-i18next';
import Icon from '../ui/Icon';
import { getCommandContext } from '../../commands/context';
import { executeCommand, executeCommandForResult } from '../../commands/registry';
import { setRunsDrawerOpen } from '../../features/layout/layoutActions';
import { showRunInPanel } from '../../features/runs/runDetail';
import { pendingRunRecord } from '../../features/runs/runSubmission';
import { workflowDocuments } from '../../features/workflow/documents';
import { logError } from '../../state/logging';
import { getRuns } from '../../state/runs';
import type { RunRecord, Workflow } from '../../types';
import {
  workflowRunSignature,
  type RunProposal,
  type RunProposalOutcome,
  type RunProposalStep,
} from '../../utils/aiAssistant';
import '../../i18n/locales/en-surfaces/aiWorkflow';

interface LiveProposal {
  /** What the workflow the proposal was made for ran as, when it was made. */
  signature: string;
  /** The workflow (tab id) the proposal would run; null when none is known. */
  target: string | null;
  /** A press is under way: a second press does nothing. */
  starting: boolean;
  /** A newer proposal for the same workflow arrived during the press: unless the press starts a run, this one is replaced. */
  replaced: boolean;
  /** Writes a decision into the saved copy of the chat that holds the proposal. */
  save?: (outcome: RunProposalOutcome) => void;
}

/** The re-run a card hands its press to; it resolves to the id of the run it started, if any. */
export type RetryRun = (run: RunRecord) => void | Promise<string | undefined>;

const liveProposals = new Map<string, LiveProposal>();
const decisions = new Map<string, RunProposalOutcome>();
const listeners = new Set<() => void>();
const holders = new Set<(key: string, outcome: RunProposalOutcome) => boolean>();
let version = 0;

function changed(): void {
  version += 1;
  for (const listener of listeners) listener();
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}

/** Re-renders the caller whenever a proposal of this page changes (a press starts or ends, one is decided or replaced). */
export function useRunProposals(): number {
  return useSyncExternalStore(subscribe, () => version);
}

/** What the person decided in this page about a proposal, kept for the chat that holds it. */
export function runProposalDecision(key: string | undefined): RunProposalOutcome | undefined {
  return key === undefined ? undefined : decisions.get(key);
}

/**
 * A chat that holds proposals takes each decision as it is made: `apply`
 * answers whether that chat holds the proposal. A decision no mounted chat
 * holds is written to the saved copy of the chat it arrived in.
 */
export function holdRunProposalDecisions(apply: (key: string, outcome: RunProposalOutcome) => boolean): () => void {
  holders.add(apply);
  return () => { holders.delete(apply); };
}

function settle(key: string, outcome: RunProposalOutcome): void {
  const entry = liveProposals.get(key);
  liveProposals.delete(key);
  decisions.set(key, outcome);
  let held = false;
  for (const apply of holders) held = apply(key, outcome) || held;
  if (!held) entry?.save?.(outcome);
  changed();
}

function update(key: string, change: Partial<LiveProposal>): void {
  const entry = liveProposals.get(key);
  if (!entry) return;
  liveProposals.set(key, { ...entry, ...change });
  changed();
}

/** Where a proposal stands: undecided in this page, decided by the person, replaced, or from an earlier page. */
export type RunProposalState = 'waiting' | 'started' | 'notNow' | 'replaced' | 'past';

export function runProposalState(key: string | undefined, outcome: RunProposalOutcome | undefined): RunProposalState {
  const decided = outcome ?? runProposalDecision(key);
  if (decided) return decided.choice === 'run' ? 'started' : decided.choice;
  return key !== undefined && liveProposals.has(key) ? 'waiting' : 'past';
}

function sameWorkflow(a: string | null, b: string | null): boolean {
  return a !== null && b !== null && workflowDocuments.currentId(a) === workflowDocuments.currentId(b);
}

/**
 * A proposal arrived in this page, made for `workflow` as it was sent: its
 * card may start a run. `target` is the workflow it would run (the tab it was
 * proposed in, or for a re-run the workflow of the stored run): an undecided
 * proposal for the same workflow is replaced by this one, and one whose press
 * is under way is replaced when that press starts nothing.
 */
export function markRunProposalLive(
  key: string,
  workflow: Pick<Workflow, 'nodes' | 'edges' | 'parameters'>,
  { target, save }: { target: string | null; save?: (outcome: RunProposalOutcome) => void },
): void {
  const replaced: string[] = [];
  for (const [other, entry] of liveProposals) {
    if (!sameWorkflow(entry.target, target)) continue;
    if (entry.starting) liveProposals.set(other, { ...entry, replaced: true });
    else replaced.push(other);
  }
  liveProposals.set(key, { signature: workflowRunSignature(workflow), target, starting: false, replaced: false, save });
  for (const other of replaced) settle(other, { choice: 'replaced' });
  changed();
}

/** The stored run a re-run starts again, as the Runs panel holds it, or as the proposal names it. */
function storedRun(proposal: RunProposal): RunRecord {
  const runId = proposal.runId ?? '';
  return getRuns().find(run => run.run_id === runId) ?? pendingRunRecord({
    run_id: runId, workflow_id: proposal.workflowId ?? undefined, workflow_name: proposal.workflowName, execution_plan: [],
  });
}

function runIdsOf(value: unknown): string[] {
  if (typeof value === 'string') return value ? [value] : [];
  return Array.isArray(value) ? value.filter((id): id is string => typeof id === 'string' && id !== '') : [];
}

/**
 * Whether the run was started in the cloud, read from its record, which is in
 * the runs state by the time the press has settled. Nothing is recorded where
 * it cannot be read: a sentence that claims the run is gone must not be shown
 * for a cloud run that is still there.
 */
function whereRunStarted(runIds: string[]): { where?: 'local' | 'cloud' } {
  const record = getRuns().find(run => run.run_id === runIds[0]);
  if (!record) return {};
  return { where: record.options?.cloud === true ? 'cloud' : 'local' };
}

/**
 * The person pressed Run on the card. The runs it started are the ones the
 * press's own submission returns, never another run listed meanwhile (a
 * re-run pressed in the Runs panel, a run started by the Run button).
 */
async function pressRun(key: string, proposal: RunProposal, onRetryRun: RetryRun | undefined): Promise<void> {
  const entry = liveProposals.get(key);
  if (!entry || entry.starting) return;
  update(key, { starting: true });
  let runIds: string[] = [];
  try {
    runIds = proposal.action === 'rerun'
      ? runIdsOf(await onRetryRun?.(storedRun(proposal)))
      : runIdsOf((await executeCommandForResult('workflow.run')).result);
  } catch (err) {
    logError('aiWorkflow.runProposal.run', err);
  } finally {
    if (runIds.length > 0) settle(key, { choice: 'run', runIds, ...whereRunStarted(runIds) });
    else if (liveProposals.get(key)?.replaced) settle(key, { choice: 'replaced' });
    else update(key, { starting: false });
  }
}

function putOff(key: string): void {
  const entry = liveProposals.get(key);
  if (!entry || entry.starting) return;
  settle(key, { choice: 'notNow' });
}

const KNOWN_KINDS = new Set(['code', 'run_folder', 'writes_file', 'sends_data', 'downloads', 'trigger', 'store']);

export interface RunProposalCardProps {
  proposal: RunProposal;
  /** The key the chat gave the proposal when it arrived; none for a proposal saved before keys were given. */
  proposalKey?: string;
  outcome?: RunProposalOutcome;
  /** The workflow on screen. */
  workflow: Workflow;
  /** A run proposed for another workflow than the one on screen: that one, and whether a tab holds it. */
  elsewhere: { id: string; name: string; open: boolean } | null;
  /** The listed steps are nodes of the workflow on screen: each entry selects its node. */
  nodesOnScreen: boolean;
  onShowWorkflow?: (id: string) => void;
  /** The Runs panel's re-run. */
  onRetryRun?: RetryRun;
}

export function RunProposalCard({
  proposal, proposalKey, outcome: savedOutcome, workflow, elsewhere, nodesOnScreen, onShowWorkflow, onRetryRun,
}: RunProposalCardProps) {
  const { t } = useTranslation();
  const titleId = useId();
  useRunProposals();
  const outcome = savedOutcome ?? runProposalDecision(proposalKey);
  const live = proposalKey !== undefined && !outcome ? liveProposals.get(proposalKey) : undefined;

  const name = proposal.workflowName || t('common.untitled');
  const title = t(proposal.action === 'rerun' ? 'aiWorkflow.runProposal.titleRerun' : 'aiWorkflow.runProposal.title', { name });

  if (!live || proposalKey === undefined) {
    const status = outcome?.choice === 'run' ? t('aiWorkflow.runProposal.started', { count: outcome.runIds.length })
      : outcome?.choice === 'notNow' ? t('aiWorkflow.runProposal.declined')
        : outcome?.choice === 'replaced' ? t('aiWorkflow.runProposal.replaced') : t('aiWorkflow.runProposal.past');
    return (
      <div className="ai-run-proposal" role="group" aria-labelledby={titleId}>
        <div className="ai-run-proposal-header">
          <Icon name={outcome?.choice === 'run' ? 'check' : 'clock'} size={14} />
          <strong id={titleId}>{title}</strong>
        </div>
        <p className="ai-run-proposal-status">{status}</p>
        {outcome?.choice === 'run' && (
          <div className="ai-run-proposal-actions">
            <button type="button" className="btn btn-sm" onClick={() => (outcome.runIds[0] ? showRunInPanel(outcome.runIds[0], outcome.where ?? 'unknown') : setRunsDrawerOpen(true))}>
              {t('aiWorkflow.runProposal.showInRuns')}
            </button>
          </div>
        )}
      </div>
    );
  }

  const key = proposalKey;
  const starting = live.starting;
  const changed = proposal.action === 'run' && !elsewhere && live.signature !== workflowRunSignature(workflow);
  const canRun = proposal.action === 'run' ? !elsewhere : Boolean(onRetryRun && proposal.runId);

  const catalog = getCommandContext()?.services.nodeCatalog();
  const typeName = (type: string) => catalog?.[type]?.display_name || type;
  const nodeOf = (id: string) => (nodesOnScreen ? workflow.nodes.find(node => node.id === id) : undefined);
  const nodeTitle = (id: string) => {
    const node = nodeOf(id);
    return node?.ui?.title || node?.node_info?.display_name || undefined;
  };
  const stepLabel = (step: RunProposalStep) => {
    const [top, ...inner] = step.id.split('/');
    if (inner.length === 0) return nodeTitle(top) || (step.type ? typeName(step.type) : step.id);
    return t('aiWorkflow.runProposal.inSubgraph', {
      step: step.type ? typeName(step.type) : inner[inner.length - 1], group: nodeTitle(top) || top,
    });
  };
  const kindText = (kind: string) => t(`aiWorkflow.runProposal.kind.${KNOWN_KINDS.has(kind) ? kind : 'other'}`);
  const nothingFound = proposal.lookAt.length === 0 && proposal.unreadable.length === 0;

  return (
    <section className="ai-run-proposal" aria-labelledby={titleId}>
      <div className="ai-run-proposal-header">
        <Icon name="play" size={14} />
        <strong id={titleId}>{title}</strong>
      </div>
      <p className="ai-run-proposal-meta">
        {proposal.action === 'rerun'
          ? t('aiWorkflow.runProposal.rerunMeta', { count: proposal.steps, runId: proposal.runId })
          : t('aiWorkflow.runProposal.steps', { count: proposal.steps })}
      </p>
      {proposal.targetNodes.length > 0 && <p className="ai-run-proposal-meta">{t('aiWorkflow.runProposal.wholeWorkflow')}</p>}
      {proposal.unreadable.length > 0 && (
        <>
          <p className="ai-run-proposal-heading">{t('aiWorkflow.runProposal.unreadable')}</p>
          <ul className="ai-run-proposal-list">
            {proposal.unreadable.map(problem => <li key={problem} className="ai-run-proposal-problem">{problem}</li>)}
            {proposal.unreadableMore > 0 && <li>{t('aiWorkflow.runProposal.more', { count: proposal.unreadableMore })}</li>}
          </ul>
        </>
      )}
      {proposal.lookAt.length > 0 && (
        <>
          <p className="ai-run-proposal-heading">{t('aiWorkflow.runProposal.lookAt')}</p>
          <ul className="ai-run-proposal-list">
            {proposal.lookAt.map(step => {
              const label = stepLabel(step);
              const top = step.id.split('/')[0];
              const content = (
                <>
                  <span className="ai-run-proposal-step-name">{label}</span>
                  <span className="ai-run-proposal-step-kind">{kindText(step.kind)}</span>
                </>
              );
              return (
                <li key={step.id}>
                  {nodeOf(top) ? (
                    <button
                      type="button"
                      className="ai-run-proposal-step"
                      title={step.id}
                      aria-label={`${t('aiWorkflow.runProposal.showNode', { name: label })}: ${kindText(step.kind)}`}
                      onClick={() => { void executeCommand('runs.showNode', { nodeId: top }); }}
                    >
                      {content}
                    </button>
                  ) : (
                    <span className="ai-run-proposal-step" title={step.id}>{content}</span>
                  )}
                </li>
              );
            })}
            {proposal.lookAtMore > 0 && <li>{t('aiWorkflow.runProposal.more', { count: proposal.lookAtMore })}</li>}
          </ul>
        </>
      )}
      {nothingFound && <p className="ai-run-proposal-meta">{t('aiWorkflow.runProposal.nothingFound')}</p>}
      {elsewhere && (
        <p className="ai-run-proposal-note" role="note">
          <Icon name="info" size={12} />
          <span>{t(elsewhere.open ? 'aiWorkflow.runProposal.madeForOtherWorkflow' : 'aiWorkflow.runProposal.madeForClosedWorkflow', { name: elsewhere.name })}</span>
        </p>
      )}
      {changed && (
        <p className="ai-run-proposal-note" role="note">
          <Icon name="info" size={12} />
          <span>{t('aiWorkflow.runProposal.changed')}</span>
        </p>
      )}
      {proposal.action === 'rerun' && !canRun && (
        <p className="ai-run-proposal-note" role="note">
          <Icon name="info" size={12} />
          <span>{t('aiWorkflow.runProposal.rerunFromRuns')}</span>
        </p>
      )}
      <div className="ai-run-proposal-actions">
        {canRun && (
          <button type="button" className="btn btn-primary btn-sm" disabled={starting} onClick={() => { void pressRun(key, proposal, onRetryRun); }}>
            {t(starting ? 'aiWorkflow.runProposal.starting' : changed ? 'aiWorkflow.runProposal.runChanged' : 'aiWorkflow.runProposal.run')}
          </button>
        )}
        {elsewhere?.open && onShowWorkflow && (
          <button type="button" className="btn btn-primary btn-sm ai-run-proposal-go" onClick={() => onShowWorkflow(elsewhere.id)}>
            {t('aiWorkflow.steps.goToWorkflow', { name: elsewhere.name })}
          </button>
        )}
        <button type="button" className="btn btn-sm" disabled={starting} onClick={() => putOff(key)}>
          {t('aiWorkflow.runProposal.notNow')}
        </button>
      </div>
    </section>
  );
}
