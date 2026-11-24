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

import { useEffect, useId, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import Icon from '../ui/Icon';
import { getCommandContext } from '../../commands/context';
import { executeCommand } from '../../commands/registry';
import { setRunsDrawerOpen } from '../../features/layout/layoutActions';
import { pendingRunRecord, runsStartedBy } from '../../features/runs/runSubmission';
import { getRuns } from '../../state/runs';
import type { RunRecord, Workflow } from '../../types';
import {
  workflowRunSignature,
  type RunProposal,
  type RunProposalOutcome,
  type RunProposalStep,
} from '../../utils/aiAssistant';

interface LiveProposal {
  /** What the workflow the proposal was made for ran as, when it was made. */
  signature: string;
  /** A press is under way: a second press does nothing. */
  starting: boolean;
}

const liveProposals = new Map<string, LiveProposal>();

/** Where a proposal stands: undecided in this page, decided by the person, or from an earlier page. */
export type RunProposalState = 'waiting' | 'started' | 'notNow' | 'past';

export function runProposalState(key: string | undefined, outcome: RunProposalOutcome | undefined): RunProposalState {
  if (outcome) return outcome.choice === 'run' ? 'started' : 'notNow';
  return key !== undefined && liveProposals.has(key) ? 'waiting' : 'past';
}

/** A proposal arrived in this page, made for `workflow` as it was sent: its card may start a run. */
export function markRunProposalLive(key: string, workflow: Pick<Workflow, 'nodes' | 'edges' | 'parameters'>): void {
  liveProposals.set(key, { signature: workflowRunSignature(workflow), starting: false });
}

/** The stored run a re-run starts again, as the Runs panel holds it, or as the proposal names it. */
function storedRun(proposal: RunProposal): RunRecord {
  const runId = proposal.runId ?? '';
  return getRuns().find(run => run.run_id === runId) ?? pendingRunRecord({
    run_id: runId, workflow_id: proposal.workflowId ?? undefined, workflow_name: proposal.workflowName, execution_plan: [],
  });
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
  onRetryRun?: (run: RunRecord) => void | Promise<void>;
  onDecide: (key: string, outcome: RunProposalOutcome) => void;
}

export function RunProposalCard({
  proposal, proposalKey, outcome, workflow, elsewhere, nodesOnScreen, onShowWorkflow, onRetryRun, onDecide,
}: RunProposalCardProps) {
  const { t } = useTranslation();
  const titleId = useId();
  const live = proposalKey !== undefined && !outcome ? liveProposals.get(proposalKey) : undefined;
  const [starting, setStarting] = useState(Boolean(live?.starting));
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);

  const name = proposal.workflowName || t('common.untitled');
  const title = t(proposal.action === 'rerun' ? 'aiWorkflow.runProposal.titleRerun' : 'aiWorkflow.runProposal.title', { name });

  if (!live || proposalKey === undefined) {
    const line = outcome?.choice === 'run'
      ? t('aiWorkflow.runProposal.started', { count: outcome.runIds.length, runId: outcome.runIds[0] })
      : outcome?.choice === 'notNow' ? t('aiWorkflow.runProposal.declined') : t('aiWorkflow.runProposal.past');
    return (
      <div className="ai-run-proposal is-settled" role="group" aria-labelledby={titleId}>
        <Icon name={outcome?.choice === 'run' ? 'check' : 'clock'} size={12} />
        <span className="ai-run-proposal-line">
          <strong id={titleId}>{title}</strong> {line}
        </span>
        {outcome?.choice === 'run' && (
          <button type="button" className="btn btn-sm" onClick={() => setRunsDrawerOpen(true)}>
            {t('aiWorkflow.runProposal.showInRuns')}
          </button>
        )}
      </div>
    );
  }

  const key = proposalKey;
  const changed = proposal.action === 'run' && !elsewhere && live.signature !== workflowRunSignature(workflow);
  const canRun = proposal.action === 'run' ? !elsewhere : Boolean(onRetryRun && proposal.runId);

  const run = async () => {
    const entry = liveProposals.get(key);
    if (!entry || entry.starting) return;
    entry.starting = true;
    setStarting(true);
    try {
      const runIds = await runsStartedBy(async () => {
        if (proposal.action === 'rerun') await onRetryRun?.(storedRun(proposal));
        else await executeCommand('workflow.run');
      });
      if (runIds.length > 0) {
        liveProposals.delete(key);
        onDecide(key, { choice: 'run', runIds });
      }
    } finally {
      entry.starting = false;
      if (mounted.current) setStarting(false);
    }
  };
  const notNow = () => {
    if (liveProposals.get(key)?.starting) return;
    liveProposals.delete(key);
    onDecide(key, { choice: 'notNow' });
  };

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
          <button type="button" className="btn btn-primary btn-sm" disabled={starting} onClick={() => { void run(); }}>
            {t(starting ? 'aiWorkflow.runProposal.starting' : changed ? 'aiWorkflow.runProposal.runChanged' : 'aiWorkflow.runProposal.run')}
          </button>
        )}
        {elsewhere?.open && onShowWorkflow && (
          <button type="button" className="btn btn-primary btn-sm ai-run-proposal-go" onClick={() => onShowWorkflow(elsewhere.id)}>
            {t('aiWorkflow.steps.goToWorkflow', { name: elsewhere.name })}
          </button>
        )}
        <button type="button" className="btn btn-sm" disabled={starting} onClick={notNow}>
          {t('aiWorkflow.runProposal.notNow')}
        </button>
      </div>
    </section>
  );
}
