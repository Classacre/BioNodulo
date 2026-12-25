// Pure (JSX-free, i18n-free) helpers for the AI assistant drawer:
//   - filterSkills: slash-command autocomplete matching for /skill commands
//   - clampDrawerWidth: keeps the resizable drawer inside sane bounds
//   - runProposalOf, runProposalNotes, workflowRunSignature: the run the
//     assistant proposes (with the code tools off it starts none itself)
// Kept separate from AIWorkflowModal so they are unit-testable in isolation.

import type { Workflow } from '../types';

export interface SkillSummary {
  name: string;
  description?: string;
  source?: string;
}

const SKILL_SUGGESTION_LIMIT = 8;

/**
 * Match skills for a slash-command query (the text after the leading '/').
 * Case-insensitive: prefix match on the skill name, or substring match on its
 * description. Name-prefix matches rank above description-only matches; order
 * within each group is stable (the engine returns skills sorted by name).
 */
export function filterSkills(
  query: string,
  skills: readonly SkillSummary[],
  limit: number = SKILL_SUGGESTION_LIMIT,
): SkillSummary[] {
  const q = query.trim().toLowerCase();
  if (!q) return skills.slice(0, limit);
  const nameMatches: SkillSummary[] = [];
  const descriptionMatches: SkillSummary[] = [];
  for (const skill of skills) {
    if (skill.name.toLowerCase().startsWith(q)) {
      nameMatches.push(skill);
    } else if ((skill.description || '').toLowerCase().includes(q)) {
      descriptionMatches.push(skill);
    }
  }
  return [...nameMatches, ...descriptionMatches].slice(0, limit);
}

export const AI_DRAWER_MIN_WIDTH = 320;
export const AI_DRAWER_DEFAULT_WIDTH = 380;
const AI_DRAWER_MAX_VW_RATIO = 0.8;

/**
 * Clamp a drawer width (px) into [AI_DRAWER_MIN_WIDTH, 80% of the viewport],
 * and to `roomPx`, what the editor's layout leaves the drawer beside the
 * canvas. Non-finite input falls back to the default width. When the
 * viewport or the room is below the minimum, the minimum wins.
 */
export function clampDrawerWidth(widthPx: number, viewportWidthPx: number, roomPx = Number.POSITIVE_INFINITY): number {
  if (!Number.isFinite(widthPx)) return AI_DRAWER_DEFAULT_WIDTH;
  const max = Math.max(AI_DRAWER_MIN_WIDTH, Math.floor(Math.min(viewportWidthPx * AI_DRAWER_MAX_VW_RATIO, roomPx)));
  return Math.min(Math.max(Math.round(widthPx), AI_DRAWER_MIN_WIDTH), max);
}

/** A step the check names for the person to look at before the run: its node (a path inside subgraphs), type and what it does. */
export interface RunProposalStep {
  id: string;
  type: string;
  kind: string;
}

/**
 * A run the assistant proposed instead of starting it (the engine's
 * run_workflow or retry_run answered status "awaiting_user"): the open
 * workflow's run, or a re-run of a stored run.
 */
export interface RunProposal {
  action: 'run' | 'rerun';
  workflowId: string | null;
  workflowName: string;
  /** The stored run a re-run starts again. */
  runId?: string;
  steps: number;
  lookAt: RunProposalStep[];
  lookAtMore: number;
  /** Why the check could not read how the workflow is stored. */
  unreadable: string[];
  unreadableMore: number;
  /** Nodes the assistant asked to run up to; the person's Run runs the whole workflow. */
  targetNodes: string[];
}

/** What the person did with a proposal, or that a newer proposal for the same workflow replaced it. */
export type RunProposalOutcome =
  // `where` says whether the run was started in the cloud; a chat saved before
  // this field was written holds none, which means "not known".
  | { choice: 'run'; runIds: string[]; where?: 'local' | 'cloud' }
  | { choice: 'notNow' }
  | { choice: 'replaced' };

const RUN_PROPOSAL_TOOLS = new Set(['run_workflow', 'retry_run']);

function record(value: unknown): Record<string, unknown> | null {
  return value && typeof value === 'object' && !Array.isArray(value) ? value as Record<string, unknown> : null;
}

function count(value: unknown): number {
  return typeof value === 'number' && Number.isFinite(value) && value > 0 ? Math.floor(value) : 0;
}

function texts(value: unknown): string[] {
  return Array.isArray(value) ? value.filter((item): item is string => typeof item === 'string') : [];
}

/** The proposal a chat step carries: a tool result of run_workflow or retry_run that started nothing. */
export function runProposalOf(step: { type?: string; name?: string; result?: Record<string, unknown> }): RunProposal | null {
  if (step.type !== 'tool_result' || !step.name || !RUN_PROPOSAL_TOOLS.has(step.name)) return null;
  const answer = record(step.result?.result);
  if (answer?.status !== 'awaiting_user') return null;
  // A saved step whose payload was too large to keep has the status only.
  const proposal = record(answer.proposal) ?? {};
  const runId = typeof proposal.run_id === 'string' && proposal.run_id ? proposal.run_id : undefined;
  return {
    action: step.name === 'retry_run' || runId ? 'rerun' : 'run',
    workflowId: typeof proposal.workflow_id === 'string' && proposal.workflow_id ? proposal.workflow_id : null,
    workflowName: typeof proposal.workflow_name === 'string' ? proposal.workflow_name : '',
    ...(runId ? { runId } : {}),
    steps: count(proposal.steps),
    lookAt: (Array.isArray(proposal.look_at) ? proposal.look_at : []).flatMap(item => {
      const entry = record(item);
      return entry && typeof entry.id === 'string' && entry.id
        ? [{ id: entry.id, type: typeof entry.type === 'string' ? entry.type : '', kind: typeof entry.kind === 'string' ? entry.kind : '' }]
        : [];
    }),
    lookAtMore: count(proposal.look_at_more),
    unreadable: texts(proposal.unreadable),
    unreadableMore: count(proposal.unreadable_more),
    targetNodes: texts(proposal.target_nodes),
  };
}

/**
 * The line the next message to the model carries about a proposal the person
 * decided on, added to the assistant's turn that made it, so the model follows
 * the run it started instead of proposing it again; none for a proposal a
 * newer one replaced. Written for the model, in English whatever the editor's
 * language. The workflow's name is left out: it is text a person or a shared
 * workflow chose, and this line is read as the assistant's own words. The
 * run ids are the engine's, quoted.
 */
export function runProposalNote(proposal: RunProposal, outcome: RunProposalOutcome): string | null {
  if (outcome.choice === 'replaced') return null;
  const what = proposal.action === 'rerun'
    ? `Your retry_run proposal for run ${JSON.stringify(proposal.runId ?? '')}`
    : 'Your run_workflow proposal';
  if (outcome.choice === 'notNow') return `[${what}: the user chose Not now; nothing was started.]`;
  const runs = outcome.runIds.map(id => JSON.stringify(id)).join(', ');
  return `[${what}: the user pressed Run and started ${outcome.runIds.length === 1 ? 'run' : 'runs'} ${runs}.]`;
}

/** The lines for the decided proposals among a turn's steps, in their order. */
export function runProposalNotes(steps: ReadonlyArray<{
  type?: string; name?: string; result?: Record<string, unknown>; runProposalOutcome?: RunProposalOutcome;
}>): string[] {
  return steps.flatMap(step => {
    const proposal = step.runProposalOutcome ? runProposalOf(step) : null;
    const note = proposal && step.runProposalOutcome ? runProposalNote(proposal, step.runProposalOutcome) : null;
    return note ? [note] : [];
  });
}

/**
 * What a run of `workflow` executes, as one comparable text: each node's id,
 * type, values and the switches that change what runs (mute, bypass, output
 * checks), the links and the run parameters. Where a node sits and how it is
 * drawn are left out, so moving or opening a node is no change to the run.
 */
export function workflowRunSignature(workflow: Pick<Workflow, 'nodes' | 'edges' | 'parameters'>): string {
  return JSON.stringify([
    workflow.nodes.map(node => [
      node.id, node.type, node.params ?? {}, Boolean(node.ui?.muted), Boolean(node.ui?.bypassed),
      node.ui?.validation ?? null,
    ]),
    workflow.edges.map(edge => [edge.from.node, edge.from.output, edge.to.node, edge.to.input]),
    workflow.parameters ?? [],
  ]);
}
