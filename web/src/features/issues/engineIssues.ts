// What the engine's check of a workflow found, as rows of the issue list: the
// answer of POST /workflow/validate, and the refusal of POST /runs, name the
// errors by node. Loaded when the engine first finds an error, an address in a
// step that most likely cannot open it, a text in a number field, a name no
// step has, a link whose types do not match, or a step that was withdrawn.

import { getDefaultStore } from 'jotai';
import type { GraphError, NodeError, ValidationErrorCode } from '@bionodulo/contract';
import type { NodeMetadata, ObjectInfo, Workflow, WorkflowNode } from '../../types';
import { isInlineFileValueSpec } from '../../utils/nodeLayout';
import { paramLabel } from '../../utils/paramLabels';
import { getInnerWorkflow, subgraphPortLabels } from '../../utils/subgraphView';
import { issueId, nodeTitleOf } from './graphChecks';
import '../../i18n/locales/en-surfaces/issues';
import { contentOf, engineIssuesAtom, issueSourcesAtom, type EngineIssue, type Issue, type IssueSeverity } from './issuesStore';

/** The errors of an answer, by node and for the workflow as a whole, and its warnings, of which only those about an address, a text for a number, a name no step has, a link whose types do not match or a withdrawn step are shown. */
export interface EngineErrors {
  node_errors?: Record<string, NodeError[]>;
  graph_errors?: GraphError[];
  warnings?: string[];
}

/** Errors about a value of a node; the others are about how the workflow is put together. */
const VALUE_CODES: ReadonlySet<ValidationErrorCode> = new Set([
  'missing_required_value', 'invalid_node_values', 'unknown_parameter', 'invalid_parameter',
]);

/** Whether an error asks for a value: by its code, or because the step has a field for the file nothing brings (graphChecks.ts words it so too). */
function asksForValue(error: NodeError | GraphError, meta: NodeMetadata | null, input: string | undefined): boolean {
  return VALUE_CODES.has(error.code)
    || (error.code === 'missing_required_input' && input !== undefined && isInlineFileValueSpec(meta?.input_types?.required?.[input]));
}

/** The engine names the node at the start of its text; the row names it already, by its title. */
const NODE_PREFIX = /^Node '[^']*'(?: \([^)]*\))?:? /;

/** An address its step cannot fetch, as the engine words it (_report_addresses in bionodulo/workflow/validation.py). */
const ADDRESS = new RegExp("^((?:Subgraph '[^']*': )*)Node '([^']*)' \\([^)]*\\): '([^']*)' holds an address that begins with ([a-z][a-z0-9+.-]*://), "
  + 'which (this step cannot fetch: it opens files only|this step reads as a path on the computer'
  + '|this step cannot fetch: it fetches [^.]*\\. (?:Use S3 Download|Choose a file)|most tools cannot open\\. Put (?:S3 Download|Input File))');

/** What the row of such a sentence says, by how the sentence goes on. */
function addressTextKey(outcome: string): string {
  if (outcome.endsWith('files only')) return 'issues.address.text';
  if (outcome.endsWith('on the computer')) return 'issues.address.localSource';
  const fromS3 = outcome.endsWith('S3 Download');
  if (outcome.startsWith('most tools')) return fromS3 ? 'issues.address.toolS3' : 'issues.address.tool';
  return fromS3 ? 'issues.address.s3Input' : 'issues.address.input';
}

interface NamedStep { nodeId: string; path: string[]; title: string; meta: NodeMetadata | null }

/** The nodes inside the subgraphs of `path`, outermost first. */
function nodesAt(path: readonly string[], workflow: Workflow): readonly WorkflowNode[] {
  let nodes: readonly WorkflowNode[] = workflow.nodes;
  for (const hostId of path) {
    const host = nodes.find(node => String(node.id) === hostId);
    nodes = (host && getInnerWorkflow(host)?.nodes) ?? [];
  }
  return nodes;
}

/** The node an id of the engine names, one inside a subgraph as `<subgraph id>/<node id>`; null when it is not there. */
function nodeNamed(id: string, workflow: Workflow, objectInfo: ObjectInfo): NamedStep | null {
  const path = id.split('/');
  const last = path.pop();
  const node = nodesAt(path, workflow).find(candidate => String(candidate.id) === last);
  const meta = (node && (objectInfo[node.type] ?? node.node_info)) ?? null;
  return node ? { nodeId: node.id, path, title: nodeTitleOf(node, meta), meta } : null;
}

/**
 * An address a step cannot fetch, in the words of the editor. The row of a
 * step inside a subgraph stands on the subgraph node, as every error of the
 * engine does there, and names the step. Null for any other text, and when the
 * node is not there: an error is then shown as the engine worded it.
 */
function addressIssue(text: string, severity: IssueSeverity, workflow: Workflow, objectInfo: ObjectInfo): EngineIssue | null {
  const [, hosts, nodeId, input, scheme, outcome] = ADDRESS.exec(text) ?? [];
  if (outcome === undefined) return null;
  const path = [...hosts.matchAll(/'([^']*)'/g)].map(host => host[1]);
  const step = nodeNamed([...path, nodeId].join('/'), workflow, objectInfo);
  const holder = path.length ? nodeNamed(path[0], workflow, objectInfo) : step;
  if (!step || !holder) return null;
  const label = paramLabel(input, step.meta?.input_types?.required?.[input] ?? step.meta?.input_types?.optional?.[input]);
  return {
    issue: {
      id: `${issueId('value', path, nodeId, input)}:${scheme}`,
      kind: 'value',
      severity,
      nodeId: holder.nodeId,
      ...(path.length ? {} : { input }),
      title: holder.title,
      message: { key: addressTextKey(outcome), values: { input: path.length ? `${step.title}: ${label}` : label, scheme } },
    },
    foundIn: contentOf(workflow, holder.nodeId),
  };
}

/** A text in a number field that its step refuses, as the engine words it (_warn_of_texts_for_numbers in bionodulo/workflow/validation.py). */
const TEXT_FOR_NUMBER = /^((?:Subgraph '[^']*': )*)Node '([^']*)' \([^)]*\): '([^']*)' holds a text where this step takes a number, /;

/** A step the engine names in a warning, by the subgraphs it says it is in; null when it is not there. */
function warnedStep(hosts: string, nodeId: string, workflow: Workflow, objectInfo: ObjectInfo) {
  const path = [...hosts.matchAll(/'([^']*)'/g)].map(host => host[1]);
  return nodeNamed([...path, nodeId].join('/'), workflow, objectInfo);
}

/**
 * A number field that holds a text, as an older or imported workflow may. A
 * warning, because the step may stand in a branch that never runs. The row
 * leads to the field, also inside a subgraph. Null for any other text, and
 * when the node is not there.
 */
function textForNumberIssue(text: string, workflow: Workflow, objectInfo: ObjectInfo): EngineIssue | null {
  const [, hosts, nodeId, input] = TEXT_FOR_NUMBER.exec(text) ?? [];
  const step = input === undefined ? null : warnedStep(hosts, nodeId, workflow, objectInfo);
  if (!step) return null;
  const inside = step.path.length > 0;
  const label = paramLabel(input, step.meta?.input_types?.required?.[input] ?? step.meta?.input_types?.optional?.[input]);
  return {
    issue: {
      id: issueId('value', step.path, step.nodeId, input),
      kind: 'value',
      severity: 'warning',
      nodeId: step.nodeId,
      ...(inside ? { path: step.path } : {}),
      input,
      title: step.title,
      message: { key: 'issues.textForNumber', values: { input: label } },
    },
    foundIn: contentOf(workflow, inside ? undefined : step.nodeId),
    ...(inside ? { whole: true } : {}),
  };
}

/** A setting that names a step or a folder which is not there, as the engine words it (_warn_of_names_without_a_step in bionodulo/workflow/validation.py). */
const NAMES_NO_STEP = /^((?:Subgraph '[^']*': )*)Node '([^']*)' \([^)]*\): '([^']*)' names no (step beside this one|group or loop of this workflow) with ('.*'), so /;

/**
 * A Retry step that lists a step which is not beside it, or a Filter Rows step
 * that picks the rows of a group or loop the workflow does not have. The run
 * goes on without a word, so it is a warning. The row leads to the field, also
 * inside a subgraph, and holds until any step changes: the name can become
 * right without an edit of this step. Null for any other text, and when the
 * node is not there.
 */
function nameWithoutAStepIssue(text: string, workflow: Workflow, objectInfo: ObjectInfo): EngineIssue | null {
  const [, hosts, nodeId, input, sought, names] = NAMES_NO_STEP.exec(text) ?? [];
  const step = names === undefined ? null : warnedStep(hosts, nodeId, workflow, objectInfo);
  if (!step) return null;
  const label = paramLabel(input, step.meta?.input_types?.required?.[input] ?? step.meta?.input_types?.optional?.[input]);
  const key = sought.startsWith('step') ? 'issues.noSuchStep' : 'issues.noSuchFolder';
  return {
    issue: {
      id: issueId('value', step.path, step.nodeId, input),
      kind: 'value',
      severity: 'warning',
      nodeId: step.nodeId,
      ...(step.path.length ? { path: step.path } : {}),
      input,
      title: step.title,
      message: { key, values: { input: label, names: names.slice(1, -1).split("', '").join(', ') } },
    },
    foundIn: contentOf(workflow),
    whole: true,
  };
}

/** A link that brings another kind of data than its input takes, as the engine words it (_warn_of_types_that_disagree in bionodulo/workflow/validation.py). */
const LINK_TYPES = /^((?:Subgraph '[^']*': )*)Node '([^']*)' \([^)]*\): '([^']*)' takes (.*), but the link from '([^']*)' \([^)]*\), output '([^']*)', brings (.*)$/;

/**
 * An input whose link brings something else, such as an annotation in the
 * reads of an aligner. A warning, because the declared types are not always
 * right. The row leads to the input, also inside a subgraph, and holds until
 * the workflow changes. Null for any other text, and when a node is not there.
 */
function linkTypesIssue(text: string, workflow: Workflow, objectInfo: ObjectInfo): EngineIssue | null {
  const [, hosts, nodeId, input, takes, sourceId, output, brings] = LINK_TYPES.exec(text) ?? [];
  const step = brings === undefined ? null : warnedStep(hosts, nodeId, workflow, objectInfo);
  const source = brings === undefined ? null : warnedStep(hosts, sourceId, workflow, objectInfo);
  if (!step || !source) return null;
  return {
    issue: {
      id: `${issueId('connection', step.path, step.nodeId, input)}:${sourceId}:${output}`,
      kind: 'connection',
      severity: 'warning',
      nodeId: step.nodeId,
      ...(step.path.length ? { path: step.path } : {}),
      input,
      title: step.title,
      message: { key: 'issues.linkTypes', values: { input: inputLabel(step, input, workflow, objectInfo), takes, source: source.title, brings } },
    },
    foundIn: contentOf(workflow),
    whole: true,
  };
}

/** The name of an input as the step shows it, a port of a subgraph too. */
function inputLabel(step: NamedStep, input: string, workflow: Workflow, objectInfo: ObjectInfo): string {
  const node = nodesAt(step.path, workflow).find(candidate => candidate.id === step.nodeId);
  const port = node?.type === 'subgraph' ? subgraphPortLabels(node, 'input_ports', objectInfo).get(input) : undefined;
  return port ?? paramLabel(input, step.meta?.input_types?.required?.[input] ?? step.meta?.input_types?.optional?.[input]);
}

/** A step whose type was withdrawn, as the engine words it (_check_level in bionodulo/workflow/validation.py). */
const WITHDRAWN = /^((?:Subgraph '[^']*': )*)Node '([^']*)' \([^)]*\) was withdrawn(?:: ([^]*))?$/;

/** The end of the reason when the step can only fail (_ALWAYS_FAILS in bionodulo/workflow/validation.py). */
const ALWAYS_FAILS = / ?This step always fails: the run will stop there, unless the workflow goes on after a failed step\.$/;

/**
 * A step whose type was withdrawn: it may still work where its tool was
 * installed by hand, or the row says that the run will stop there. It is a
 * warning either way, because the step may stand in a branch that never runs.
 * The row leads to the step, also inside a subgraph. Null for any other text,
 * and when the node is not there.
 */
function withdrawnIssue(text: string, workflow: Workflow, objectInfo: ObjectInfo): EngineIssue | null {
  const [, hosts, nodeId, reason] = WITHDRAWN.exec(text) ?? [];
  const step = nodeId === undefined ? null : warnedStep(hosts, nodeId, workflow, objectInfo);
  if (!step) return null;
  const { path } = step;
  const inside = path.length > 0;
  const detail = reason?.replace(ALWAYS_FAILS, '');
  return {
    issue: {
      id: issueId('withdrawn', path, nodeId),
      kind: 'withdrawn',
      severity: 'warning',
      nodeId: step.nodeId,
      ...(inside ? { path } : {}),
      title: step.title,
      message: { key: detail === reason ? 'issues.withdrawn' : 'issues.withdrawnFails' },
      ...(detail ? { detail } : {}),
    },
    foundIn: contentOf(workflow, inside ? undefined : step.nodeId),
    ...(inside ? { whole: true } : {}),
  };
}

/**
 * Nodes wired in a circle, by their titles in the order they are linked. Null
 * when the engine did not say which (an older one), or a node is not there:
 * then its own text is shown. The row leads to the first of them, or to the
 * loop or subgraph node that holds the circle.
 */
function circleIssue(error: NodeError | GraphError, workflow: Workflow, objectInfo: ObjectInfo, holderId?: string): EngineIssue | null {
  if (error.code !== 'cycle' || !error.node_ids?.length) return null;
  const circle = error.node_ids.map(id => nodeNamed(id, workflow, objectInfo));
  const first = holderId === undefined ? circle[0] : nodeNamed(holderId, workflow, objectInfo);
  if (!first || circle.includes(null)) return null;
  const titles = circle.map(node => node!.title);
  return {
    issue: {
      id: `engine:${holderId ?? ''}:cycle:${error.node_ids.join(',')}`,
      kind: 'connection',
      severity: 'blocker',
      nodeId: first.nodeId,
      ...(first.path.length ? { path: first.path } : {}),
      title: first.title,
      message: { key: 'issues.cycle', values: { nodes: [...titles, titles[0]].join(' → ') } },
    },
    foundIn: contentOf(workflow),
    whole: true,
  };
}

/** A step that the passes of separate loops feed, as the engine words it (meeting_step_text in bionodulo/workflow/control_flow.py). */
const SEPARATE_LOOPS = /^((?:Subgraph '[^']*': )*)Node '([^']*)' gets values from the passes of the loops ('.*'), which are not inside each other, /;

/**
 * Such a step, with the loops by their titles, and by their ids too where two
 * have one title. The row leads to the step, also inside a subgraph. Null for
 * any other text, and when a node is not there.
 */
function separateLoopsIssue(error: NodeError | GraphError, workflow: Workflow, objectInfo: ObjectInfo): EngineIssue | null {
  const [, hosts, nodeId, named] = SEPARATE_LOOPS.exec(error.message) ?? [];
  const step = named === undefined ? null : warnedStep(hosts, nodeId, workflow, objectInfo);
  if (!step) return null;
  const loops = [...named.matchAll(/'([^']*)'/g)].map(([, id]) => warnedStep(hosts, id, workflow, objectInfo));
  if (loops.includes(null)) return null;
  const titles = loops.map(loop => loop!.title);
  const names = loops.map(loop => (titles.filter(title => title === loop!.title).length > 1 ? `${loop!.title} (${loop!.nodeId})` : loop!.title));
  return {
    issue: {
      id: issueId('connection', step.path, step.nodeId, 'loops'),
      kind: 'connection',
      severity: 'blocker',
      nodeId: step.nodeId,
      ...(step.path.length ? { path: step.path } : {}),
      title: step.title,
      message: { key: 'issues.separateLoops', values: { loops: names.join(', ') } },
    },
    foundIn: contentOf(workflow),
    whole: true,
  };
}

/** An error about a step inside a subgraph: the engine reports it on the subgraph and names the step in its text. */
const INSIDE = /^((?:Subgraph '[^']*': )+)Node '([^']*)'(?: \([^)]*\))?:? ([^]*)$/;
/** What is left of that text for an input nothing fills. */
const MISSING_INPUT = /^missing required input '([^']*)'$/;

/** Such an error on the step itself, by its title, so that Locate leads to it. Null for any other text, and when the step is not there. */
function insideIssue(error: NodeError | GraphError, workflow: Workflow, objectInfo: ObjectInfo): EngineIssue | null {
  const [, hosts, nodeId, text] = INSIDE.exec(error.message) ?? [];
  const step = text === undefined ? null : warnedStep(hosts, nodeId, workflow, objectInfo);
  if (!step) return null;
  const input = MISSING_INPUT.exec(text)?.[1];
  const kind = asksForValue(error, step.meta, input) ? 'value' : 'connection';
  return {
    issue: {
      id: input === undefined ? `engine:${[...step.path, step.nodeId].join('/')}:${text}` : issueId(kind, step.path, step.nodeId, input),
      kind,
      severity: 'blocker',
      nodeId: step.nodeId,
      path: step.path,
      ...(input === undefined ? {} : { input }),
      title: step.title,
      message: input === undefined
        ? { key: 'issues.engine', values: { text } }
        : { key: kind === 'value' ? 'issues.set' : 'issues.connect', values: { input: inputLabel(step, input, workflow, objectInfo) } },
    },
    foundIn: contentOf(workflow),
    whole: true,
  };
}

function engineIssue(error: NodeError | GraphError, workflow: Workflow, objectInfo: ObjectInfo, nodeId?: string): EngineIssue {
  const worded = circleIssue(error, workflow, objectInfo, nodeId) ?? addressIssue(error.message, 'blocker', workflow, objectInfo)
    ?? separateLoopsIssue(error, workflow, objectInfo) ?? insideIssue(error, workflow, objectInfo);
  if (worded) return worded;
  const node = workflow.nodes.find(candidate => candidate.id === nodeId);
  const meta = node ? objectInfo[node.type] ?? node.node_info ?? null : null;
  const input = 'input' in error && error.input ? error.input : undefined;
  const kind = asksForValue(error, meta, input) ? 'value' : 'connection';
  const spec = input === undefined ? undefined : meta?.input_types?.required?.[input];
  // The engine also refuses a value that is only the *** of a masked copy: "Set {input}" would not say what is wrong.
  const written = input === undefined ? undefined : node?.params?.[input];
  const isWrong = error.code === 'missing_required_value' && written !== undefined && written !== null && written !== '';
  const issue: Issue = {
    id: input === undefined ? `engine:${nodeId ?? ''}:${error.message}` : issueId(kind, [], nodeId ?? '', input),
    kind,
    severity: 'blocker',
    ...(node ? { nodeId: node.id } : {}),
    title: node ? nodeTitleOf(node, meta) : nodeId ?? '',
    // A known input without a value reads as the editor's own check words it.
    ...(input !== undefined && spec && !isWrong
      ? { input, message: { key: kind === 'value' ? 'issues.set' : 'issues.connect', values: { input: paramLabel(input, spec) } } }
      : { ...(input === undefined ? {} : { input }), message: { key: 'issues.engine', values: { text: error.message.replace(NODE_PREFIX, '') } } }),
  };
  return { issue, foundIn: contentOf(workflow, issue.nodeId) };
}

/**
 * Lists what the engine found in `workflow`, and returns what stops a run of
 * it. The check of a selection says nothing about the other nodes (`part`):
 * what was known of them stays.
 */
export function publishEngineErrors(workflow: Workflow, errors: EngineErrors, { part = false } = {}): Issue[] {
  const store = getDefaultStore();
  const { objectInfo } = store.get(issueSourcesAtom);
  const found = [
    ...Object.entries(errors.node_errors ?? {}).flatMap(([nodeId, list]) => list.map(error => engineIssue(error, workflow, objectInfo, nodeId))),
    ...(errors.graph_errors ?? []).map(error => engineIssue(error, workflow, objectInfo)),
    ...(errors.warnings ?? []).flatMap(text => addressIssue(text, 'warning', workflow, objectInfo) ?? textForNumberIssue(text, workflow, objectInfo)
      ?? nameWithoutAStepIssue(text, workflow, objectInfo) ?? linkTypesIssue(text, workflow, objectInfo) ?? []),
    // Steps withdrawn for one reason stand together: the panel gives the reason once.
    ...(errors.warnings ?? []).flatMap(text => withdrawnIssue(text, workflow, objectInfo) ?? [])
      .sort((a, b) => (a.issue.detail ?? '').localeCompare(b.issue.detail ?? '')),
  ];
  const workflowId = workflow.id ?? null;
  store.set(engineIssuesAtom, previous => {
    const ids = new Set(found.map(({ issue }) => issue.id));
    const kept = part && previous.workflowId === workflowId ? previous.found.filter(({ issue }) => !ids.has(issue.id)) : [];
    return { workflowId, found: [...found, ...kept] };
  });
  return found.flatMap(({ issue }) => (issue.severity === 'blocker' ? [issue] : []));
}
