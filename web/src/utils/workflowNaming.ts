// Auto-naming heuristic for workflows.
//
// When a workflow is untitled (or empty), look at the dominant tools and
// categories in the node graph to produce a short, recognisable name such as
// BWA plus samtools alignment instead of forcing the user to think one up.
// Used by Save / Save-as flows that need a default; callers
// remain free to override.

import i18n from '../i18n';
import type { Workflow, WorkflowNode } from '../types';
import { isDrawingOnly } from './drawingOnly';

const UNTITLED = new Set(['', 'untitled', 'untitled workflow', 'new workflow']);

// The number that tells one new tab from another: "Untitled (2)".
const NUMBER = /\s+\(\d+\)$/;

export function isUntitledWorkflowName(name: string): boolean {
  return UNTITLED.has(name.trim().replace(NUMBER, '').toLowerCase());
}

/** The name as a tab shows it: an untitled one in the language of the editor, with its number. */
export function shownWorkflowName(name: string): string {
  return isUntitledWorkflowName(name) ? `${i18n.t('common.untitled')}${NUMBER.exec(name.trim())?.[0] ?? ''}` : name;
}

/** Whether a workflow still has the name a new tab gets. A stored one can lack a name. */
export function hasNewTabName(name: string | undefined): boolean {
  return name?.replace(NUMBER, '') === i18n.t('common.untitled');
}

/**
 * `name`, or "name (2)", "name (3)" and so on when an open tab already has
 * it (case and surrounding spaces ignored). A name that already ends in a
 * number in brackets counts on from there: a copy of "QC (2)" is "QC (3)".
 */
export function distinctWorkflowName(name: string, taken: Iterable<string>): string {
  const names = new Set(Array.from(taken, existing => existing.trim().toLowerCase()));
  const trimmed = name.trim();
  if (!names.has(trimmed.toLowerCase())) return trimmed;
  const numbered = /^(.*\S)\s+\((\d+)\)$/.exec(trimmed);
  const base = numbered ? numbered[1] : trimmed;
  for (let n = numbered ? Number(numbered[2]) + 1 : 2; ; n += 1) {
    const candidate = `${base} (${n})`;
    if (!names.has(candidate.toLowerCase())) return candidate;
  }
}

function tally(nodes: WorkflowNode[]): { tools: Map<string, number>; categories: Map<string, number> } {
  const tools = new Map<string, number>();
  const categories = new Map<string, number>();
  for (const node of nodes) {
    if (isDrawingOnly(node)) continue;
    const meta = node.node_info;
    // Node metadata historically used this field as a boolean. Persisted and
    // imported workflows can still carry that shape, so only arrays name tools.
    const externalTools = meta?.requires_external_tools;
    for (const tool of Array.isArray(externalTools) ? externalTools : []) {
      if (typeof tool === 'string' && tool) tools.set(tool, (tools.get(tool) ?? 0) + 1);
    }
    const category = meta?.category;
    if (typeof category === 'string' && category) categories.set(category, (categories.get(category) ?? 0) + 1);
  }
  return { tools, categories };
}

function topKeys<T>(map: Map<T, number>, n: number): T[] {
  return Array.from(map.entries()).sort(([, a], [, b]) => b - a).slice(0, n).map(([k]) => k);
}

function translatedCategoryName(category: string): string {
  const translated = i18n.t(`workflowNaming.categories.${category}`);
  return translated === `workflowNaming.categories.${category}`
    ? category.toLowerCase()
    : String(translated);
}

/**
 * Pick a name for a workflow based on the tools / categories used. Returns
 * an empty string when the workflow has no useful signal (e.g. only notes).
 */
export function suggestWorkflowName(workflow: Workflow): string {
  const nodes = workflow.nodes || [];
  if (nodes.length === 0) return '';
  const { tools, categories } = tally(nodes);
  const topTools = topKeys(tools, 2);
  const topCategory = topKeys(categories, 1)[0];
  const verb = topCategory ? translatedCategoryName(topCategory) : i18n.t('workflowNaming.fallbackCategory');

  if (topTools.length === 0) {
    return topCategory ? i18n.t('workflowNaming.categoryWorkflow', { category: translatedCategoryName(topCategory) }) : '';
  }
  if (topTools.length === 1) {
    return `${topTools[0]} ${verb}`.replace(/\s+/g, ' ').trim();
  }
  return `${topTools.join(' + ')} ${verb}`.replace(/\s+/g, ' ').trim();
}

/**
 * Return a suggestion when the workflow's current name reads as "untitled",
 * otherwise return the existing name unchanged so callers can use this as a
 * "default" without overriding a deliberate user choice.
 */
export function resolveWorkflowName(workflow: Workflow): string {
  const current = (workflow.name || '').trim();
  if (current && !isUntitledWorkflowName(current)) return current;
  const suggested = suggestWorkflowName(workflow);
  return suggested || current || i18n.t('workflowNaming.untitledWorkflow');
}
