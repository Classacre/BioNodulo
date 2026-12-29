// What the editor can tell about a workflow before it runs, from the graph and
// the node catalogue alone: a required input that nothing feeds, a required
// parameter that has no value. Each is a blocker (but see below), found at every
// subgraph level and reported with the path of subgraphs it lies in.
//
// When is a required input filled? An input drawn as a connection point (a
// file, a table, an object handed on by another step) is filled by a link or
// by a path that is not blank: the empty text the editor stores in a new
// node's inputs means nothing there (requiredParamUnset, as on the node body).
// A parameter drawn as a field follows the engine's rule
// (bionodulo/workflow/validation.py): a stored value fills it, empty text
// included, and so does a catalogue default; shipped workflows store "" in
// such fields on purpose (a filter whose operator needs no value, a model a
// step treats as "none yet"), and the gate does not refuse what the engine and
// the step accept. But the field says "Required", and most steps stop at an
// empty text, so it is a warning, unless the step declares that the text may be
// empty (`may_be_empty`). An empty default does not say that. Blanks are a
// text: a separator or a pattern can be a space.
//
// A password that an export left out reads *** and is asked for again, also in
// an optional field: the engine refuses it there as well.

import { isFlagOn } from '../../components/canvas/model/nodeFlags';
import type { InputSpec, NodeMetadata, ObjectInfo, WorkflowEdge, WorkflowNode } from '../../types';
import { isDrawingOnly } from '../../utils/drawingOnly';
import { getVisibleInputSpecs } from '../../utils/nodeInputVisibility';
import { isInlineFileValueSpec, isInteractiveWidgetSpec } from '../../utils/nodeLayout';
import { paramLabel } from '../../utils/paramLabels';
import { LEFT_OUT, requiredParamUnset, severalText } from '../../utils/paramValidation';
import { getInnerWorkflow, getSubgraphPorts } from '../../utils/subgraphView';
import type { Issue } from './issuesStore';

interface Level {
  nodes: readonly WorkflowNode[];
  edges: readonly WorkflowEdge[];
}

/** The node's catalogue entry, else the metadata saved with it. */
function metaOf(node: WorkflowNode, objectInfo: ObjectInfo): NodeMetadata | null {
  return objectInfo[node.type] ?? node.node_info ?? null;
}

export function nodeTitleOf(node: WorkflowNode, meta: NodeMetadata | null): string {
  return node.ui?.title || meta?.display_name || node.type || node.id;
}

/** Whether a node takes part in a run: drawing-only, muted and bypassed nodes do not. */
export function isCheckedNode(node: WorkflowNode, meta: NodeMetadata | null): boolean {
  return !isDrawingOnly(node) && !meta?.visual_only && !isFlagOn(node, 'muted') && !isFlagOn(node, 'bypassed');
}

export function issueId(kind: Issue['kind'], path: readonly string[], nodeId: string, input = ''): string {
  return `${kind}:${[...path, nodeId].join('/')}:${input}`;
}

/** `${node}:${input}` of every input a link of the level ends on. */
function linkedInputs(edges: readonly WorkflowEdge[]): Set<string> {
  return new Set(edges.map(edge => `${edge.to.node}:${edge.to.input}`));
}

/** An input drawn as a connection point; a parameter field otherwise. A file input with a picker is both, and counts as a point. */
function drawnAsPort(spec: InputSpec): boolean {
  return !isInteractiveWidgetSpec(spec) || isInlineFileValueSpec(spec);
}

/** Whether a required input would reach its step empty (see the head of this file for the rule). */
export function requiredInputUnfilled(
  params: Record<string, unknown>, key: string, spec: InputSpec, linked: boolean, port: boolean,
): boolean {
  if (port) {
    const value = params[key];
    // A list without a path in it is no file either.
    return requiredParamUnset({ required: true, linked, value: Array.isArray(value) ? severalText(value, true) : value, spec });
  }
  if (linked || (Object.prototype.hasOwnProperty.call(params, key) && params[key] !== undefined)) return false;
  return spec.default === undefined;
}

/** A required text field that holds nothing, where neither the step nor one of its choices says that nothing is a value (see the head of this file). */
function requiredTextEmpty(params: Record<string, unknown>, key: string, spec: InputSpec, linked: boolean): boolean {
  return !linked && spec.type === 'STRING' && !spec.password && !spec.may_be_empty && !spec.options?.includes('')
    && (params[key] ?? '') === '' && (spec.default ?? '') === '';
}

/**
 * The inputs of one node that would be empty when it runs. A port (an input
 * drawn as a connection point only) asks for a link; a parameter drawn as a
 * field asks for a value.
 */
function nodeProblems(
  node: WorkflowNode, meta: NodeMetadata, linked: ReadonlySet<string>, path: readonly string[],
): Issue[] {
  const params = node.params ?? {};
  const issues: Issue[] = [];
  const { required, optional } = getVisibleInputSpecs(meta, params);
  for (const [key, spec] of Object.entries({ ...required, ...optional })) {
    const isLinked = linked.has(`${node.id}:${key}`);
    if (spec.password && params[key] === LEFT_OUT && !isLinked) {
      issues.push({
        id: issueId('value', path, node.id, key),
        kind: 'value',
        severity: 'blocker',
        nodeId: node.id,
        ...(path.length ? { path: [...path] } : {}),
        input: key,
        title: nodeTitleOf(node, meta),
        message: { key: 'issues.enterAgain', values: { input: paramLabel(key, spec) } },
      });
    }
    if (!(key in required)) continue;
    const unfilled = requiredInputUnfilled(params, key, spec, isLinked, drawnAsPort(spec));
    if (!unfilled && !requiredTextEmpty(params, key, spec, isLinked)) continue;
    // A file input with a picker asks for a file; a plain point asks for a link.
    const kind = isInteractiveWidgetSpec(spec) || isInlineFileValueSpec(spec) ? 'value' : 'connection';
    const port = kind === 'connection';
    const label = paramLabel(key, spec);
    issues.push({
      id: issueId(kind, path, node.id, key),
      kind,
      severity: unfilled ? 'blocker' : 'warning',
      nodeId: node.id,
      ...(path.length ? { path: [...path] } : {}),
      input: key,
      title: nodeTitleOf(node, meta),
      message: { key: port ? 'issues.connect' : unfilled ? 'issues.set' : 'issues.emptyField', values: { input: label } },
    });
  }
  return issues;
}

/**
 * The input ports of a subgraph node whose inner input needs a value that
 * only the outside can give: the inner input is required and empty, and no
 * link reaches the port. A port is named by the input it leads to and that
 * input's node, not by its stored name ("in__trim__reads").
 */
function subgraphPortProblems(
  host: WorkflowNode, inner: Level, objectInfo: ObjectInfo, linked: ReadonlySet<string>, path: readonly string[],
): Issue[] {
  const issues: Issue[] = [];
  for (const port of getSubgraphPorts(host, 'input_ports')) {
    if (linked.has(`${host.id}:${port.name}`)) continue;
    const target = inner.nodes.find(node => node.id === port.innerNodeId);
    if (!target) continue;
    const meta = metaOf(target, objectInfo);
    if (!meta || !isCheckedNode(target, meta)) continue;
    const params = target.params ?? {};
    const spec = getVisibleInputSpecs(meta, params).required[port.innerSlot];
    if (!spec) continue;
    const unfilled = requiredInputUnfilled(params, port.innerSlot, spec, false, drawnAsPort(spec));
    if (!unfilled && !requiredTextEmpty(params, port.innerSlot, spec, false)) continue;
    issues.push({
      id: issueId('connection', path, host.id, port.name),
      kind: 'connection',
      severity: unfilled ? 'blocker' : 'warning',
      nodeId: host.id,
      ...(path.length ? { path: [...path] } : {}),
      input: port.name,
      title: nodeTitleOf(host, metaOf(host, objectInfo)),
      message: { key: 'issues.connectPort', values: { input: paramLabel(port.innerSlot, spec), node: nodeTitleOf(target, meta) } },
    });
  }
  return issues;
}

function checkLevel(level: Level, objectInfo: ObjectInfo, path: readonly string[], fedFromOutside: ReadonlySet<string>): Issue[] {
  const linked = linkedInputs(level.edges);
  for (const key of fedFromOutside) linked.add(key);
  const issues: Issue[] = [];
  for (const node of level.nodes) {
    if (node.type === 'subgraph') {
      if (isFlagOn(node, 'muted') || isFlagOn(node, 'bypassed')) continue;
      const inner = getInnerWorkflow(node);
      if (!inner) continue;
      issues.push(...subgraphPortProblems(node, inner, objectInfo, linked, path));
      // An inner input wired to one of the subgraph's ports is fed from outside; the port answers for it.
      const fed = new Set(getSubgraphPorts(node, 'input_ports').map(port => `${port.innerNodeId}:${port.innerSlot}`));
      issues.push(...checkLevel(inner, objectInfo, [...path, node.id], fed));
      continue;
    }
    const meta = metaOf(node, objectInfo);
    if (!meta || !isCheckedNode(node, meta)) continue;
    issues.push(...nodeProblems(node, meta, linked, path));
  }
  return issues;
}

/** Every required input of the workflow that would be empty when it runs, at every subgraph level. */
export function checkGraph(workflow: Level, objectInfo: ObjectInfo): Issue[] {
  return checkLevel(workflow, objectInfo, [], new Set());
}
