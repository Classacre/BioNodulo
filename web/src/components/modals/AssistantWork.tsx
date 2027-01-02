// An answer of the assistant shows what the assistant said. How it came to it
// (reasoning, in-between texts, tools, status lines, the model's name) stands
// behind one quiet line under the answer, closed until the person opens it.
// While the assistant works that line says what it is doing; after, what it
// used and how long it took.

import { useId, useState } from 'react';
import { useTranslation } from 'react-i18next';
import Icon from '../ui/Icon';
import type { AIChatStep } from '../../api/aiChat';
import { getCommandContext } from '../../commands/context';
import { runProposalOf, type RunProposalOutcome } from '../../utils/aiAssistant';
import { renderMarkdownToHtml } from '../../utils/markdown';
import { hideSecrets } from '../../utils/secretInputs';
import { runProposalState, type RunProposalState } from './AssistantRunProposal';
import '../../i18n/locales/en-surfaces/aiWorkflow';

/** What the fold reads of a step of the chat. */
export interface WorkStep extends Pick<AIChatStep, 'type' | 'content' | 'id' | 'status' | 'name' | 'arguments' | 'result' | 'duration_ms'> {
  runProposalKey?: string;
  runProposalOutcome?: RunProposalOutcome;
}

/** A step and its place among the turn's steps. */
export type Placed<S> = [step: S, index: number];

/**
 * A status line the editor wrote itself (stopped, interrupted, attachments not
 * sent again). The engine's own lines about the model have an id or are running.
 */
function isNotice(step: WorkStep): boolean {
  return step.type === 'status' && !step.id && step.status !== 'running';
}

/** A piece of the reply, as it arrives or whole. */
function isReply(step: WorkStep): boolean {
  return step.type === 'reply' || step.type === 'reply_delta';
}

/** A piece of the reply with words in it. A model may send only line breaks before it calls a tool. */
function saysReply(step: WorkStep): boolean {
  return isReply(step) && step.content.trim() !== '';
}

/**
 * The steps of an answer, by where they are shown: what the assistant said,
 * what the person has to act on or must know, and the rest, which is folded.
 * As long as there is no reply (still working, stopped, failed) the last
 * in-between text is in sight: it stays where it was read until newer text
 * comes, and a stopped answer is not empty.
 */
export function answerParts<S extends WorkStep>(steps: readonly S[]): {
  said: Placed<S>[];
  needed: Placed<S>[];
  work: S[];
} {
  const replied = steps.some(saysReply);
  let last = -1;
  if (!replied) steps.forEach((step, index) => { if (step.type === 'commentary') last = index; });
  const said: Placed<S>[] = [];
  const needed: Placed<S>[] = [];
  const work: S[] = [];
  steps.forEach((step, index) => {
    if (saysReply(step) || index === last) said.push([step, index]);
    else if (isReply(step)) return;
    else if (step.type === 'propose_changes' || step.type === 'error' || isNotice(step)) needed.push([step, index]);
    else {
      // A proposed run has its card in sight and its row among the tools.
      if (runProposalOf(step)) needed.push([step, index]);
      work.push(step);
    }
  });
  return { said, needed, work };
}

/** What a tool was given or answered as text, without the passwords and keys typed into the steps it holds. */
export function shownJson(value: unknown): string {
  return JSON.stringify(hideSecrets(value, getCommandContext()?.services.nodeCatalog()), null, 2);
}

function toolResultState(step: WorkStep): 'completed' | 'error' | 'cancelled' {
  const inner = step.result?.result;
  if (step.result?.status === 'cancelled' ||
      (inner && typeof inner === 'object' && (inner as Record<string, unknown>).status === 'cancelled')) {
    return 'cancelled';
  }
  return step.status === 'error' ? 'error' : 'completed';
}

function displayToolName(name: string | undefined, fallback: string): string {
  const spaced = (name || fallback).replace(/[_-]+/g, ' ').trim();
  return spaced.charAt(0).toUpperCase() + spaced.slice(1);
}

interface ToolUse<S> { call?: S; result?: S }
type WorkItem<S> = { tool: ToolUse<S> } | { step: S };

/** The folded steps as rows: a tool's call and its answer are one. */
function workItems<S extends WorkStep>(work: readonly S[]): WorkItem<S>[] {
  const items: WorkItem<S>[] = [];
  const unanswered: ToolUse<S>[] = [];
  for (const step of work) {
    if (step.type === 'tool_call') {
      const tool: ToolUse<S> = { call: step };
      unanswered.push(tool);
      items.push({ tool });
    } else if (step.type === 'tool_result') {
      const at = unanswered.findIndex(({ call }) => (step.id ? call?.id === step.id : !call?.id && call?.name === step.name));
      if (at >= 0) unanswered.splice(at, 1)[0].result = step;
      else items.push({ tool: { result: step } });
    } else {
      items.push({ step });
    }
  }
  return items;
}

/** What the row of a run tool says about a run the assistant proposed, by where the person's decision stands. */
const PROPOSAL_ROW_TEXT: Record<RunProposalState, string> = {
  waiting: 'aiWorkflow.steps.proposed',
  started: 'aiWorkflow.steps.proposedStarted',
  notNow: 'aiWorkflow.steps.proposedNotNow',
  replaced: 'aiWorkflow.steps.proposedReplaced',
  past: 'aiWorkflow.steps.proposedPast',
};

function ToolRow<S extends WorkStep>({ tool: { call, result }, streaming }: { tool: ToolUse<S>; streaming: boolean }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const name = call?.name || result?.name;
  // A run the assistant only proposed has not run: the row says where the person's decision stands.
  const proposal = result && runProposalOf(result) ? runProposalState(result.runProposalKey, result.runProposalOutcome) : null;
  const outcome = result ? toolResultState(result) : streaming ? 'running' : 'unanswered';
  const state = proposal ? PROPOSAL_ROW_TEXT[proposal] : `aiWorkflow.steps.${outcome === 'error' ? 'failed' : outcome}`;
  const icon = proposal
    ? (proposal === 'started' ? 'check' : 'clock')
    : outcome === 'completed' ? 'check' : outcome === 'running' ? 'clock' : 'warning';
  return (
    <li className={`ai-step-tool-call${!proposal && outcome === 'error' ? ' failed' : ''}`}>
      <button type="button" className="ai-step-header" aria-expanded={open} onClick={() => setOpen(!open)}>
        <Icon name={icon} size={12} />
        <span className="ai-step-name" title={name}>{displayToolName(name, t('aiWorkflow.steps.tool'))}</span>
        <span className="ai-step-state">{t(state)}</span>
        {typeof result?.duration_ms === 'number' && (
          <span className="ai-step-time">{t('aiWorkflow.fold.seconds', { seconds: (result.duration_ms / 1000).toFixed(1) })}</span>
        )}
      </button>
      {open && call && (
        <>
          <div className="ai-work-caption">{t('aiWorkflow.steps.given')}</div>
          <pre className="ai-step-pre">{shownJson(call.arguments ?? {})}</pre>
        </>
      )}
      {open && result && (
        <>
          <div className="ai-work-caption">{t('aiWorkflow.steps.answer')}</div>
          <pre className="ai-step-pre">{shownJson(result.result ?? {})}</pre>
        </>
      )}
    </li>
  );
}

/** A status line about the model: what came of it, once later steps tell. */
function StatusRow({ step, later, streaming }: { step: WorkStep; later: readonly WorkStep[]; streaming: boolean }) {
  const { t } = useTranslation();
  const outcome = step.status !== 'running' ? undefined
    : later.some(next => ['commentary', 'tool_call', 'reply', 'propose_changes'].includes(next.type)) ? 'received'
      : later.some(next => next.type === 'error') ? 'error'
        : streaming ? undefined : 'ended';
  return (
    <li className="ai-step-status">
      <Icon name={outcome === 'received' ? 'check' : outcome === 'error' ? 'warning' : 'clock'} size={12} />
      {outcome === 'received' ? t('aiWorkflow.steps.modelReceived')
        : outcome === 'error' ? t('aiWorkflow.steps.modelFailed')
          : outcome === 'ended' ? t('aiWorkflow.steps.modelEnded') : step.content}
    </li>
  );
}

export interface AssistantWorkProps<S extends WorkStep> {
  /** All steps of the turn, and those of them that are folded (answerParts). */
  steps: readonly S[];
  work: readonly S[];
  streaming: boolean;
  /** Seconds the answer has taken so far, or took; none where a saved turn does not say. */
  seconds?: number;
  model?: string;
  onStop: () => void;
}

export function AssistantWork<S extends WorkStep>({ steps, work, streaming, seconds, model, onStop }: AssistantWorkProps<S>) {
  const { t } = useTranslation();
  const bodyId = useId();
  const [open, setOpen] = useState(false);
  if (!streaming && work.length === 0 && !model) return null;

  const items = workItems(work);
  const tools = items.flatMap(item => ('tool' in item ? [item.tool] : []));
  const failed = tools.filter(({ result }) => result && !runProposalOf(result) && toolResultState(result) === 'error').length;
  const time = seconds === undefined ? null : t('aiWorkflow.fold.seconds', { seconds });
  const summary = [
    tools.length ? t('aiWorkflow.fold.used', { count: tools.length }) : t('aiWorkflow.fold.details'),
    failed ? t('aiWorkflow.fold.failed', { count: failed }) : null,
    time,
  ].filter(Boolean).join(' · ');

  // What it is doing now, by the newest of: a tool called or answered, text on the way, the reply.
  const latest = [...steps].reverse().find(step =>
    step.type === 'tool_call' || step.type === 'tool_result' || step.type === 'commentary' || saysReply(step));
  const doing = latest?.type === 'tool_call'
    ? displayToolName(latest.name, t('aiWorkflow.steps.tool'))
    : t(latest && saysReply(latest) ? 'aiWorkflow.generation.writing'
      : steps.length ? 'aiWorkflow.generation.thinking' : 'aiWorkflow.generation.queued');
  const toggle = () => setOpen(value => !value);

  return (
    <div className="ai-work">
      <div className="ai-work-line">
        {/* The button is the same element while it works and after, so it keeps the focus and stays open. */}
        <button
          type="button"
          className="ai-work-toggle"
          aria-expanded={open}
          aria-controls={open ? bodyId : undefined}
          aria-label={streaming ? t('aiWorkflow.fold.details') : undefined}
          onClick={toggle}
        >
          <Icon name={open ? 'chevronDown' : 'chevronRight'} size={12} />
          {!streaming && <span>{summary}</span>}
        </button>
        {streaming && (
          <>
            <span className="ai-spinner" aria-hidden="true" />
            {/* Only this is read out: the seconds beside it change all the time. */}
            <span className={`ai-work-doing${latest?.type === 'tool_call' ? ' ai-step-name' : ''}`} role="status" onClick={toggle}>{doing}</span>
            <span className="ai-work-time">{time}</span>
            <button type="button" className="btn btn-sm btn-ghost ai-work-stop" onClick={onStop} title={t('aiWorkflow.generation.stopTitle')}>
              {t('aiWorkflow.generation.stop')}
            </button>
          </>
        )}
      </div>
      {open && (
        <ul className="ai-work-body" id={bodyId}>
          {items.map((item, index) => {
            if ('tool' in item) return <ToolRow key={index} tool={item.tool} streaming={streaming} />;
            const { step } = item;
            if (step.type === 'status') {
              return <StatusRow key={index} step={step} later={steps.slice(steps.indexOf(step) + 1)} streaming={streaming} />;
            }
            const thinking = step.type === 'thinking';
            return (
              <li key={index} className={thinking ? 'ai-step-thinking' : 'ai-step-commentary'}>
                <div className="ai-work-caption">{t(thinking ? 'aiWorkflow.steps.reasoning' : 'aiWorkflow.steps.assistantUpdate')}</div>
                {thinking
                  ? <pre className="ai-step-pre">{step.content}</pre>
                  : <div className="ai-markdown" dangerouslySetInnerHTML={{ __html: renderMarkdownToHtml(step.content) }} />}
              </li>
            );
          })}
          {!streaming && model && <li className="ai-model-badge">{model}</li>}
        </ul>
      )}
    </div>
  );
}
