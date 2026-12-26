// Everything that would stop a run of the open workflow, or stopped its last
// one, as one list. Five sources feed it: the graph checks (an input nothing
// fills), the engine's own check of the workflow, the dependency report (tools
// this computer lacks), the host check (programs the app itself needs) and the
// newest run of the workflow (the nodes that failed). The Issues panel lists
// it, the canvas marks the nodes and ports it names, the rail and the Run
// button count it, and the run gate reads it before a run is sent. Texts are keys and values, so a row follows
// the language; only what a tool or a run said is shown as it came.

import { useEffect, useLayoutEffect, useRef } from 'react';
import { useTranslation } from 'react-i18next';
import { atom, getDefaultStore, useAtomValue, type Atom } from 'jotai';
import { selectAtom } from 'jotai/utils';
import { apiGet } from '../../api/client';
import { safeValidateHostStatus } from '../../api/validators';
import { failureReason, nodeParamsHash } from '../runFeedback/runResults';
import { logError } from '../../state/logging';
import { hostStatusAtom } from '../../state/runAtoms';
import { canvasRunAtom, isActiveRun } from '../../state/runs';
import type { HostStatus, LinuxOnlyStep, NodeMetadata, ObjectInfo, ResolveReport, RunRecord, Workflow, WorkflowNode } from '../../types';
import { getInnerWorkflow } from '../../utils/subgraphView';
import { runContentKey } from '../runs/foreignContent';
import type { PanelBadge } from '../panels/panelRegistry';
import { checkGraph, nodeTitleOf } from './graphChecks';

export type IssueKind = 'connection' | 'value' | 'withdrawn' | 'tools' | 'host' | 'run';
export type IssueSeverity = 'blocker' | 'warning';

/** A text as a locale key and the values it is filled with. */
export interface IssueText {
  key: string;
  values?: Record<string, string | number>;
}

/** What a row's Fix button does: a command, with the label it is shown under. */
export interface IssueFix {
  labelKey: string;
  commandId: string;
  args?: unknown;
}

export interface Issue {
  /** Stable while the problem lasts: the same input of the same node keeps its id. */
  id: string;
  kind: IssueKind;
  /** A blocker stops Run; a warning is listed and asked about. */
  severity: IssueSeverity;
  /** The node at its own level, when the problem has one. */
  nodeId?: string;
  /** The subgraph nodes, outermost first, that hold the node. */
  path?: string[];
  /** The input of the node that is empty. */
  input?: string;
  /** The bold part of the row: the node's title, or the tool's name. */
  title: string;
  message: IssueText;
  /** What a run or a tool said, or why a step was withdrawn, shown as it came. */
  detail?: string;
  /** A tool issue: the titles of the nodes that need the tool. */
  neededBy?: string[];
  fix?: IssueFix;
  /** A run issue: the run it is from. */
  runId?: string;
  /** A run issue whose node was edited since that run. */
  stale?: boolean;
}

/** The order the panel's sections and the next-issue command follow. */
export const ISSUE_KINDS: readonly IssueKind[] = ['connection', 'value', 'withdrawn', 'tools', 'host', 'run'];

/** The kinds the run gate stops at. */
export const GATED_KINDS: ReadonlySet<IssueKind> = new Set(['connection', 'value']);

/** What the open tab gives the issue list; the shell publishes it with useIssueSources. */
export interface IssueSources {
  workflow: Workflow | null;
  objectInfo: ObjectInfo;
  /** The dependency report of the open workflow; null where this computer does not run it. */
  resolveReport: ResolveReport | null;
  /** This computer's engine runs the workflow: the tools it lacks are issues. */
  localHost: boolean;
  /** The programs the app needs on this computer are checked (the desktop and a local server). */
  hostChecks: boolean;
}

const store = getDefaultStore();

export const issueSourcesAtom = atom<IssueSources>({
  workflow: null, objectInfo: {}, resolveReport: null, localHost: false, hostChecks: false,
});

/** The graph checks of one workflow, recomputed a moment after it changes. */
export const graphIssuesAtom = atom<{ workflowId: string | null; issues: Issue[] }>({ workflowId: null, issues: [] });

/** A problem only the engine's check found, with the content of the workflow it found it in. */
export interface EngineIssue {
  issue: Issue;
  /** contentOf the node, or of the whole workflow for a problem of no one node. */
  foundIn: string;
  /** The problem is one of several nodes, though its row names one: an edit of any node takes it away. */
  whole?: true;
}

export const engineIssuesAtom = atom<{ workflowId: string | null; found: EngineIssue[] }>({ workflowId: null, found: [] });

/** What a check of a node (or of the whole workflow) read: its values, its flags and its links. */
export function contentOf(workflow: Workflow, nodeId?: string): string {
  if (nodeId === undefined) return runContentKey(workflow);
  return runContentKey({
    id: workflow.id,
    nodes: workflow.nodes.filter(node => node.id === nodeId),
    edges: workflow.edges.filter(edge => edge.from.node === nodeId || edge.to.node === nodeId),
  });
}

/** The engine's problems that still hold: an edit of the node or its links takes its problems away until the next check. */
function engineIssues({ workflowId, found }: { workflowId: string | null; found: EngineIssue[] }, workflow: Workflow | null, graph: Issue[]): Issue[] {
  if (!workflow || workflowId !== (workflow.id ?? null)) return [];
  return found
    .filter(({ issue, foundIn, whole }) => foundIn === contentOf(workflow, whole ? undefined : issue.nodeId)
      // An empty input the graph check lists too, on the node itself or inside a subgraph node.
      && !(issue.input && graph.some(other => other.path?.[0] === issue.nodeId
        || (other.nodeId === issue.nodeId && other.input === issue.input))))
    .map(({ issue }) => issue);
}

/** Waiting for an edit to settle before the graph is checked again. */
export const GRAPH_CHECK_DELAY_MS = 150;

const ENVIRONMENT_FIX: IssueFix = { labelKey: 'issues.fix.installEnvironment', commandId: 'issues.installEnvironment' };

/** A package or tool name without a version or channel ("fastp>=0.23" -> "fastp"). */
function bareName(spec: string): string {
  return spec.replace(/^[\w.-]+::/, '').split(/[<>=!~\s[]/)[0].trim();
}

/** A node of the workflow at any level: the subgraph nodes that hold it, outermost first. */
interface NodeAt {
  node: WorkflowNode;
  path: string[];
}

/** Every node of the workflow, a subgraph's own nodes right after the subgraph node. */
function allNodes(nodes: readonly WorkflowNode[], path: string[] = []): NodeAt[] {
  return nodes.flatMap(node => {
    const inner = node.type === 'subgraph' ? getInnerWorkflow(node) : null;
    return [{ node, path }, ...(inner ? allNodes(inner.nodes, [...path, node.id]) : [])];
  });
}

/** The canvas id of a node at its level: inside a subgraph, the ids of the levels joined by dots. */
function viewIdOf({ node, path }: NodeAt): string {
  return [...path, node.id].join('.');
}

interface ToolNeed {
  /** The nodes of the workflow that need the tool, at every level, in workflow order. */
  nodes: NodeAt[];
  titles: string[];
}

function nodesOfTypes(workflow: Workflow, types: readonly string[], objectInfo: ObjectInfo): ToolNeed {
  const wanted = new Set(types);
  const nodes = allNodes(workflow.nodes).filter(({ node }) => wanted.has(node.type));
  return { nodes, titles: nodes.map(({ node }) => nodeTitleOf(node, objectInfo[node.type] ?? null)) };
}

/** The nodes whose catalogue entry names one of the packages among what they need, without the types this Mac installs nothing for. */
function nodesNeedingPackage(workflow: Workflow, names: string[], objectInfo: ObjectInfo, report: ResolveReport): ToolNeed {
  const leftOut = new Set(report.linux_only_steps?.map(step => step.node_type));
  const types = new Set<string>();
  for (const { node } of allNodes(workflow.nodes)) {
    if (leftOut.has(node.type)) continue;
    const meta: NodeMetadata | undefined = objectInfo[node.type];
    const needs = [...meta?.required_conda_packages ?? [], ...meta?.requires_external_tools ?? []].map(bareName);
    if (names.some(name => needs.includes(name))) types.add(node.type);
  }
  return nodesOfTypes(workflow, [...types], objectInfo);
}

function toolIssue(id: string, title: string, key: string, need: ToolNeed, fix: IssueFix | undefined): Issue {
  const first = need.nodes[0];
  return {
    id,
    kind: 'tools',
    severity: 'warning',
    ...(first ? { nodeId: first.node.id } : {}),
    ...(first?.path.length ? { path: first.path } : {}),
    title,
    message: { key },
    ...(need.titles.length ? { neededBy: [...new Set(need.titles)] } : {}),
    ...(fix ? { fix } : {}),
  };
}

/** The reasons a step runs on Linux only (LINUX_ONLY of its class) that the editor says in its own words; any other is shown as the engine words it. */
const LINUX_ONLY_KEYS: Readonly<Record<string, string>> = {
  'its code runs in a sandbox that a Mac does not have': 'issues.tools.linuxOnlySandbox',
};

/** Why a step cannot run on this Mac, and what to do. */
function linuxOnlyText({ reason, message }: LinuxOnlyStep): IssueText {
  const key = LINUX_ONLY_KEYS[reason];
  return key ? { key } : { key: 'issues.tools.linuxOnlyOther', values: { text: message } };
}

/** One warning per step that this Mac cannot run whatever is installed. */
export function linuxOnlyIssues(report: ResolveReport, workflow: Workflow, objectInfo: ObjectInfo): Issue[] {
  if (!report.linux_only_steps?.length) return [];
  const nodes = new Map(allNodes(workflow.nodes).map(at => [[...at.path, at.node.id].join('/'), at]));
  return report.linux_only_steps.flatMap(step => {
    const at = nodes.get(step.node_id);
    return at ? [{
      id: `tools:linuxOnly:${step.node_id}`,
      kind: 'tools' as const,
      severity: 'warning' as const,
      nodeId: at.node.id,
      ...(at.path.length ? { path: at.path } : {}),
      title: nodeTitleOf(at.node, objectInfo[at.node.type] ?? null),
      message: linuxOnlyText(step),
    }] : [];
  });
}

/** Whether the report lets a local run start without anything installed first. */
export function reportReady(report: ResolveReport): boolean {
  return Boolean(report.execution_ready ?? report.env_ready);
}

/**
 * One warning per tool the workflow needs and this computer lacks, whatever
 * the report calls it (a program, a Python or R package, a package of the
 * workflow's environment that is not installed yet), one per node type that
 * is not installed at all, and one per step this Mac cannot run.
 */
export function toolIssues(report: ResolveReport | null, workflow: Workflow | null, objectInfo: ObjectInfo): Issue[] {
  if (!report || !workflow || (reportReady(report) && !report.has_issues)) return [];
  const fix = report.installable ? ENVIRONMENT_FIX : undefined;
  const issues: Issue[] = [];
  const named = new Set<string>();
  for (const item of report.missing_nodes ?? []) {
    const need = nodesOfTypes(workflow, [item.node_type], objectInfo);
    issues.push(toolIssue(`tools:node:${item.node_type}`, need.titles[0] ?? item.node_type, 'issues.tools.nodeType', need, undefined));
  }
  issues.push(...linuxOnlyIssues(report, workflow, objectInfo));
  for (const group of report.refused_tools ?? []) {
    const names = group.map(bareName);
    names.forEach(name => named.add(name));
    issues.push(toolIssue(`tools:refused:${names}`, group.join(' + '), 'issues.tools.notOnMac', nodesNeedingPackage(workflow, names, objectInfo, report), undefined));
  }
  // The programs of a refused package have their row already.
  for (const item of (report.missing_executables ?? []).filter(exe => !named.has(bareName(exe.conda_package || exe.name)))) {
    named.add(bareName(item.conda_package || item.name));
    named.add(item.name);
    issues.push(toolIssue(`tools:program:${item.name}`, item.name, 'issues.tools.program', nodesOfTypes(workflow, item.node_types, objectInfo), fix));
  }
  for (const item of report.missing_packages ?? []) {
    named.add(item.name);
    // The step runs in the app's own Python, which an install of the environment does not touch.
    issues.push({
      ...toolIssue(`tools:python:${item.name}`, item.name, 'issues.tools.python', nodesOfTypes(workflow, item.node_types, objectInfo), undefined),
      detail: item.message,
    });
  }
  for (const item of report.missing_r_packages ?? []) {
    named.add(item.name);
    const row = toolIssue(`tools:r:${item.name}`, item.name, 'issues.tools.r', nodesOfTypes(workflow, item.node_types, objectInfo), fix);
    issues.push(item.installable === false ? { ...row, fix: undefined, detail: item.message } : row);
  }
  if (!reportReady(report)) {
    // The environment the workflow runs in is not installed: each of its
    // packages not named above is a tool still to install. An environment
    // that is there can still not be ready to run in (the engine runs steps
    // outside it, or a runtime it needs is missing): then nothing is missing
    // from it, and the row says only that it is not ready.
    if (!report.env_ready) {
      for (const spec of report.required_packages ?? []) {
        const name = bareName(spec);
        if (!name || named.has(name)) continue;
        named.add(name);
        issues.push(toolIssue(`tools:env:${name}`, name, 'issues.tools.environment', nodesNeedingPackage(workflow, [name], objectInfo, report), fix));
      }
    }
    if (issues.length === 0 && (report.errors ?? []).length === 0) {
      issues.push({
        id: 'tools:environment', kind: 'tools', severity: 'warning', title: '',
        message: { key: report.env_ready ? 'issues.tools.environmentNotReady' : 'issues.tools.environmentMissing' },
        ...(fix ? { fix } : {}),
      });
    }
  }
  (report.errors ?? []).forEach((error, index) => {
    issues.push({
      id: `tools:error:${index}`, kind: 'tools', severity: 'warning', title: '',
      message: { key: 'issues.tools.checkFailed' }, detail: error,
    });
  });
  return issues;
}

/** The programs this computer lacks that the app needs, one warning each. */
export function hostIssues(status: HostStatus | null): Issue[] {
  if (!status || status.ready) return [];
  return (status.missing_required ?? []).map(tool => {
    const installable = Boolean(status.checks?.[tool]?.auto_installable);
    return {
      id: `host:${tool}`,
      kind: 'host',
      severity: 'warning',
      title: tool,
      message: { key: installable ? 'issues.host.missing' : 'issues.host.missingManual' },
      ...(installable ? { fix: { labelKey: 'issues.fix.installTool', commandId: 'issues.installHostTool', args: { tool } } } : {}),
    } satisfies Issue;
  });
}

/** The optional programs this computer lacks, listed below the required ones. */
export function optionalHostTools(status: HostStatus | null): string[] {
  return status && !status.ready ? status.missing_optional ?? [] : [];
}

/**
 * The failures of the newest run of the open workflow, while no newer run
 * of it is under way: one per failed node, dimmed once the node was edited.
 */
export function runIssues(run: RunRecord | null, workflow: Workflow | null, objectInfo: ObjectInfo): Issue[] {
  if (!run || !workflow || isActiveRun(run)) return [];
  const nodes = new Map(workflow.nodes.map(node => [node.id, node]));
  const issues: Issue[] = [];
  for (const status of run.node_statuses) {
    if (status.status !== 'error') continue;
    const node = nodes.get(status.node_id);
    // Inside a subgraph node, the step that failed there is where to look.
    const inside = status.failed_inside;
    const inner = inside && allNodes(workflow.nodes).find(at => viewIdOf(at) === [...inside.path, inside.node_id].join('.'));
    const shown = inner?.node ?? node;
    const submitted = run.node_params_hash?.[status.node_id];
    issues.push({
      id: `run:${run.run_id}:${status.node_id}`,
      kind: 'run',
      severity: 'warning',
      ...(shown ? { nodeId: shown.id } : {}),
      ...(inner ? { path: inner.path } : {}),
      title: shown ? nodeTitleOf(shown, objectInfo[shown.type] ?? null) : (status.type ?? status.node_id),
      message: { key: 'issues.run.failed' },
      detail: status.error ? failureReason(status.error) : undefined,
      runId: run.run_id,
      stale: Boolean(node && submitted !== undefined && submitted !== nodeParamsHash(node)),
    });
  }
  if (issues.length === 0 && run.status === 'error' && run.error) {
    issues.push({
      id: `run:${run.run_id}`, kind: 'run', severity: 'warning', title: run.workflow_name || workflow.name,
      message: { key: 'issues.run.runFailed' }, detail: run.error, runId: run.run_id,
    });
  }
  return issues;
}

/** One entry per id, the first source's: a later source never doubles a row. */
function merged(...lists: Issue[][]): Issue[] {
  const seen = new Set<string>();
  const out: Issue[] = [];
  for (const issue of lists.flat()) {
    if (seen.has(issue.id)) continue;
    seen.add(issue.id);
    out.push(issue);
  }
  return out;
}

export const issuesAtom: Atom<Issue[]> = atom(get => {
  const { workflow, objectInfo, resolveReport, localHost, hostChecks } = get(issueSourcesAtom);
  const checked = get(graphIssuesAtom);
  const graph = workflow && checked.workflowId === (workflow.id ?? null) ? checked.issues : [];
  return merged(
    graph,
    engineIssues(get(engineIssuesAtom), workflow, graph),
    localHost ? toolIssues(resolveReport, workflow, objectInfo) : [],
    hostChecks ? hostIssues(get(hostStatusAtom)) : [],
    runIssues(get(canvasRunAtom), workflow, objectInfo),
  );
});

export const issueCountAtom = atom(get => get(issuesAtom).length);
export const blockerCountAtom = atom(get => get(issuesAtom).filter(issue => issue.severity === 'blocker').length);

/**
 * The Issues rail button's count. While something stops a run it counts
 * those, in their colour: the same number as the mark on the Run button.
 * Otherwise it counts what there is to look at. Its words say which.
 */
export function useIssuesBadge(): PanelBadge {
  const count = useAtomValue(issueCountAtom);
  const blockers = useAtomValue(blockerCountAtom);
  const { t } = useTranslation();
  if (count === 0) return null;
  if (blockers === 0) return { text: count, label: t('issues.badge.toLook', { count }) };
  const others = count - blockers;
  const blocking = t('issues.badge.blocking', { count: blockers });
  return { text: blockers, tone: 'danger', label: others > 0 ? `${blocking}, ${t('issues.badge.more', { count: others })}` : blocking };
}

/** The titles of the subgraph nodes that hold an issue's node, outermost first: where to look for it. */
export function issueSubgraphTitles(issue: Pick<Issue, 'path'>, workflow: Workflow | null, objectInfo: ObjectInfo): string[] {
  const titles: string[] = [];
  let nodes = workflow?.nodes ?? [];
  for (const id of issue.path ?? []) {
    const host = nodes.find(node => node.id === id);
    if (!host) break;
    titles.push(nodeTitleOf(host, objectInfo[host.type] ?? null));
    nodes = getInnerWorkflow(host)?.nodes ?? [];
  }
  return titles;
}

/** The canvas id of an issue's node: inside a subgraph, the ids of the levels joined by dots. */
export function issueViewId(issue: Pick<Issue, 'nodeId' | 'path'>): string | null {
  if (!issue.nodeId) return null;
  return [...issue.path ?? [], issue.nodeId].join('.');
}

/** The canvas ids of the subgraph nodes that hold an issue's node, outermost first. */
function hostViewIds(issue: Pick<Issue, 'path'>): string[] {
  const path = issue.path ?? [];
  return path.map((_, index) => path.slice(0, index + 1).join('.'));
}

function sameIssues(a: readonly Issue[], b: readonly Issue[]): boolean {
  return a.length === b.length && a.every((issue, index) => issue.id === b[index].id && issue.title === b[index].title && issue.stale === b[index].stale);
}

// One atom per node on the canvas, kept while a node shows it: nodes come and
// go with every level entered, workflow opened and node deleted.
const nodeAtoms = new Map<string, { atom: Atom<Issue[]>; users: number }>();

/**
 * The issues of one node of the canvas (by its canvas id), and for a subgraph
 * node those of the nodes inside it. A tool is marked on the node by its own
 * outline, so tool and host issues are not among them.
 */
export function issuesForNodeAtomFamily(viewId: string): Atom<Issue[]> {
  const cached = nodeAtoms.get(viewId);
  if (cached) return cached.atom;
  const created = selectAtom(
    issuesAtom,
    issues => issues.filter(issue => issue.kind !== 'tools' && issue.kind !== 'host'
      && (issueViewId(issue) === viewId || hostViewIds(issue).includes(viewId))),
    sameIssues,
  );
  nodeAtoms.set(viewId, { atom: created, users: 0 });
  return created;
}

/** The issues of one node of the canvas, for a component that shows them; its atom goes when the last such component does. */
export function useNodeIssues(viewId: string): Issue[] {
  const nodeAtom = issuesForNodeAtomFamily(viewId);
  const issues = useAtomValue(nodeAtom);
  useEffect(() => {
    const entry = nodeAtoms.get(viewId) ?? { atom: nodeAtom, users: 0 };
    entry.users += 1;
    nodeAtoms.set(viewId, entry);
    return () => {
      entry.users -= 1;
      if (entry.users === 0 && nodeAtoms.get(viewId) === entry) nodeAtoms.delete(viewId);
    };
  }, [viewId, nodeAtom]);
  return issues;
}

/** The canvas ids, at every level, of the nodes whose type needs something this computer lacks, or that it cannot run: the canvas outlines them. */
export const missingToolNodeIdsAtom = selectAtom(
  atom(get => {
    const { workflow, resolveReport, localHost } = get(issueSourcesAtom);
    if (!localHost || !workflow || !resolveReport?.has_issues) return new Set<string>();
    const types = new Set<string>();
    for (const item of resolveReport.missing_nodes ?? []) types.add(item.node_type);
    for (const list of [resolveReport.missing_executables, resolveReport.missing_packages, resolveReport.missing_r_packages]) {
      for (const item of list ?? []) item.node_types.forEach(type => types.add(type));
    }
    const stopped = new Set(resolveReport.linux_only_steps?.map(step => step.node_id.split('/').join('.')));
    return new Set(allNodes(workflow.nodes).filter(at => types.has(at.node.type) || stopped.has(viewIdOf(at))).map(viewIdOf));
  }),
  ids => ids,
  (a, b) => a.size === b.size && [...a].every(id => b.has(id)),
);

/** The names of the tools a node of the canvas (by its canvas id) needs and this computer lacks, for its tooltip. */
export function missingToolsOf(viewId: string): string[] {
  const { workflow, resolveReport, localHost } = store.get(issueSourcesAtom);
  const type = workflow ? allNodes(workflow.nodes).find(at => viewIdOf(at) === viewId)?.node.type : undefined;
  if (!localHost || !type || !resolveReport) return [];
  const names = [
    ...(resolveReport.missing_executables ?? []).filter(item => item.node_types.includes(type)).map(item => item.name),
    ...(resolveReport.missing_packages ?? []).filter(item => item.node_types.includes(type)).map(item => item.name),
    ...(resolveReport.missing_r_packages ?? []).filter(item => item.node_types.includes(type)).map(item => item.name),
  ];
  return [...new Set(names)];
}

/** Why a node of the canvas (by its canvas id) cannot run on this Mac, for its tooltip; null for one that can. */
export function linuxOnlyTextOf(viewId: string): IssueText | null {
  const { resolveReport, localHost } = store.get(issueSourcesAtom);
  const step = localHost && resolveReport?.linux_only_steps?.find(({ node_id }) => node_id.split('/').join('.') === viewId);
  return step ? linuxOnlyText(step) : null;
}

/** Checks the open workflow's graph now and publishes the result; what the run gate starts from. */
export function recheckGraph(workflow: Workflow, objectInfo: ObjectInfo): Issue[] {
  const issues = checkGraph(workflow, objectInfo);
  store.set(graphIssuesAtom, { workflowId: workflow.id ?? null, issues });
  return issues;
}

/**
 * Reads the host check into the list: at start, and with `refresh` after one
 * of its programs was installed, when the backend checks again.
 */
export async function refreshHostStatus({ refresh = false }: { refresh?: boolean } = {}): Promise<void> {
  try {
    const result = safeValidateHostStatus(await apiGet<unknown>(refresh ? '/api/host_status?refresh=true' : '/api/host_status'));
    if (result.ok) store.set(hostStatusAtom, result.value as HostStatus);
    else logError('host_status.validate', result.error);
  } catch {
    /* offline: the list keeps what it had */
  }
}

let resolveOpenWorkflow: (() => Promise<unknown>) | null = null;

/** Asks for the open workflow's dependency report again, as after installing its environment. */
export function recheckTools(): Promise<unknown> {
  return resolveOpenWorkflow?.() ?? Promise.resolve(null);
}

/**
 * Publishes what the open tab gives the issue list and keeps its graph
 * checked: at once when another workflow comes on screen, a moment after an
 * edit otherwise, so typing does not re-check on every key.
 */
export function useIssueSources(sources: IssueSources & { resolve: (workflow: Workflow) => Promise<unknown> }): void {
  const { workflow, objectInfo, resolveReport, localHost, hostChecks, resolve } = sources;
  useLayoutEffect(() => {
    store.set(issueSourcesAtom, { workflow, objectInfo, resolveReport, localHost, hostChecks });
  }, [workflow, objectInfo, resolveReport, localHost, hostChecks]);
  useLayoutEffect(() => {
    resolveOpenWorkflow = workflow ? () => resolve(workflow) : null;
  }, [workflow, resolve]);
  const checkedId = useRef<string | null | undefined>(undefined);
  useEffect(() => {
    if (!workflow) return undefined;
    const id = workflow.id ?? null;
    if (checkedId.current !== id) {
      checkedId.current = id;
      recheckGraph(workflow, objectInfo);
      return undefined;
    }
    const timer = window.setTimeout(() => recheckGraph(workflow, objectInfo), GRAPH_CHECK_DELAY_MS);
    return () => window.clearTimeout(timer);
  }, [workflow, objectInfo]);
}
