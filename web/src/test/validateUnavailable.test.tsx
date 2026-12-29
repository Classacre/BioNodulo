import { act, renderHook } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { NodeError } from '@bionodulo/contract';
import '../i18n';
import { ApiError } from '../api/client';
import { submitWorkflowRun, type RunSubmissionHost } from '../features/runs/runSubmission';
import { refusalText } from '../features/runs/runRefusal';
import { engineIssuesAtom, issueSourcesAtom, issuesAtom, issuesForNodeAtomFamily, recheckGraph, runIssues } from '../features/issues/issuesStore';
import { useWorkflowValidation, type WorkflowValidation } from '../hooks/workflow/useWorkflowValidation';
import { dismissAllNotifications, getNotificationsSnapshot } from '../state/notifications';
import { flushLogs, logsAtom, setLogs } from '../state/logs';
import { openPanelsAtom } from '../state/layoutAtoms';
import { getRuns, setRuns } from '../state/runs';
import type { ObjectInfo, RunRecord, Workflow, WorkflowEdge } from '../types';

const mocks = vi.hoisted(() => ({ apiPost: vi.fn() }));
vi.mock('../api/client', async importOriginal => ({ ...await importOriginal<typeof import('../api/client')>(), apiPost: mocks.apiPost }));
vi.mock('../state/logging', async importOriginal => ({ ...await importOriginal<typeof import('../state/logging')>(), logError: vi.fn() }));

const store = getDefaultStore();
const objectInfo = {
  align: { display_name: 'Align reads', input_types: { required: { reads: { type: 'FASTQ' } } } },
} as unknown as ObjectInfo;
const node = (id: string, params: Record<string, unknown> = {}) => ({ id, type: 'align', position: [0, 0], params: { reads: 'a.fq', ...params } });
const edge = (from: string, to: string) => ({ id: `${from}-${to}`, from: { node: from, output: 'out' }, to: { node: to, input: 'extra' } }) as unknown as WorkflowEdge;
const workflow = {
  id: 'wf', version: '2.0', app: 'bionodulo', name: 'Calc', description: '', outputs: {}, nodes: [node('a'), node('b')], edges: [],
} as unknown as Workflow;
const show = (wf: Workflow) => {
  store.set(issueSourcesAtom, { workflow: wf, objectInfo, resolveReport: null, localHost: true, hostChecks: false });
  recheckGraph(wf, objectInfo);
};
const refused = (nodeErrors: Record<string, NodeError[]>, graph: string[] = []) => ({
  valid: false, errors: [...Object.values(nodeErrors).flat().map(error => error.message), ...graph],
  node_errors: nodeErrors, graph_errors: graph.map(message => ({ code: 'cycle' as const, message })),
});
const unknownParameter = refused({ a: [{ code: 'unknown_parameter', message: "Node 'a' (align) refers to an unknown parameter 'depth'" }] });
const rows = () => store.get(issuesAtom).map(issue => [issue.nodeId, issue.kind, issue.title, issue.message.values?.text ?? issue.message.key]);

function host(validate: () => Promise<WorkflowValidation>, submit: RunSubmissionHost['submit'] = async () => ({ run_id: 'r1' } as RunRecord)) {
  return {
    editorMode: false, objectInfo, validate: vi.fn(validate), submit: vi.fn(submit),
    resolve: vi.fn(async () => ({ execution_ready: true, env_ready: true } as never)),
    cloudRuns: { poll: vi.fn(), rememberSource: vi.fn(), reconcileSubmission: vi.fn() },
  } as unknown as RunSubmissionHost & { submit: ReturnType<typeof vi.fn>; validate: ReturnType<typeof vi.fn> };
}

beforeEach(() => {
  vi.clearAllMocks();
  setRuns([]);
  setLogs([]);
  dismissAllNotifications();
  store.set(engineIssuesAtom, { workflowId: null, found: [] });
  store.set(openPanelsAtom, []);
  show(workflow);
});

describe('a check the engine did not answer', () => {
  it.each([new TypeError('Failed to fetch'), new ApiError('HTTP 500', 500, 'Server Error', null)])('is not a valid workflow and names no errors (%s)', async failure => {
    mocks.apiPost.mockRejectedValue(failure);
    const { result } = renderHook(() => useWorkflowValidation(() => true));
    await expect(result.current.validate(workflow)).resolves.toEqual({ valid: false, errors: [], unavailable: true });
  });

  it('keeps what an earlier check found', async () => {
    const { result } = renderHook(() => useWorkflowValidation(() => true));
    mocks.apiPost.mockResolvedValueOnce(unknownParameter).mockRejectedValueOnce(new Error('offline'));
    await act(async () => { await result.current.validate(workflow); });
    await act(async () => { await result.current.validate(workflow); });
    expect(rows()).toHaveLength(1);
  });

  it('starts nothing until the person asks for it, and then runs the tab as it is now', async () => {
    const editor = host(async () => ({ valid: false, errors: [], unavailable: true }));
    const edited = { ...workflow, name: 'Calc, edited' };
    editor.openWorkflow = () => edited;
    await expect(submitWorkflowRun({ workflow, mode: 'local' }, editor)).resolves.toEqual([]);
    expect(editor.submit).not.toHaveBeenCalled();
    const [toast] = getNotificationsSnapshot();
    expect(toast).toMatchObject({ tone: 'warning', title: 'Could not check the workflow', expiresAt: null });

    toast.actions?.[0].onClick();
    await vi.waitFor(() => expect(getRuns().map(run => run.run_id)).toEqual(['r1']));
    expect(editor.validate).toHaveBeenCalledTimes(1);
    expect(editor.submit).toHaveBeenCalledWith(edited, expect.anything());
  });

  it('stops a run nobody pressed as well', async () => {
    const editor = host(async () => ({ valid: false, errors: [], unavailable: true }));
    await submitWorkflowRun({ workflow, mode: 'local', trigger: 'auto' }, editor);
    expect(editor.submit).not.toHaveBeenCalled();
    expect(getNotificationsSnapshot()).toHaveLength(1);
  });
});

describe('the errors of the engine', () => {
  const validateWith = async (answer: unknown, wf = workflow, targets?: string[]) => {
    mocks.apiPost.mockResolvedValueOnce(answer);
    const { result } = renderHook(() => useWorkflowValidation(() => true));
    await act(async () => { await result.current.validate(wf, targets); });
  };

  it('are listed on the nodes they name, and the workflow as a whole without one', async () => {
    await validateWith(refused(unknownParameter.node_errors, ['The workflow contains a cycle: a -> b -> a']));
    expect(rows()).toEqual([
      ['a', 'value', 'Align reads', "refers to an unknown parameter 'depth'"],
      [undefined, 'connection', '', 'The workflow contains a cycle: a -> b -> a'],
    ]);
    expect(store.get(issuesForNodeAtomFamily('a'))).toHaveLength(1);
    expect(store.get(issuesForNodeAtomFamily('b'))).toHaveLength(0);
  });

  it('go when the node or a link of it changes, not when another node does', async () => {
    await validateWith(refused(unknownParameter.node_errors, ['cycle']));
    show({ ...workflow, nodes: [{ ...workflow.nodes[0], position: [50, 50] }, workflow.nodes[1]] });
    expect(rows()).toHaveLength(2);
    show({ ...workflow, nodes: [workflow.nodes[0], { ...workflow.nodes[1], params: { reads: 'b.fq' } }] });
    expect(rows().map(row => row[0])).toEqual(['a']);
    show({ ...workflow, nodes: [{ ...workflow.nodes[0], params: { reads: 'b.fq' } }, workflow.nodes[1]] });
    expect(rows().map(row => row[0])).toEqual([]);
    show({ ...workflow, edges: [edge('b', 'a')] });
    expect(rows()).toEqual([]);
  });

  it('go with the next check that finds none', async () => {
    await validateWith(unknownParameter);
    await validateWith({ valid: true, errors: [], node_errors: {}, graph_errors: [] });
    expect(rows()).toEqual([]);
  });

  it('count an empty input once when the editor found it too', async () => {
    const empty = { ...workflow, nodes: [node('a', { reads: undefined }), node('b')] } as unknown as Workflow;
    show(empty);
    expect(rows()).toHaveLength(1);
    await validateWith(refused({ a: [{ code: 'missing_required_input', message: "Node 'a' (align) missing required input 'reads'", input: 'reads' }] }), empty);
    expect(rows()).toHaveLength(1);
  });

  it('of a selection leave what is known of the other nodes', async () => {
    await validateWith(unknownParameter);
    await validateWith(refused({ b: [{ code: 'invalid_type', message: "Node 'b' (align) is broken" }] }), workflow, ['b']);
    expect(rows().map(row => row[0])).toEqual(['b', 'a']);
  });
});

describe('a run the engine refuses', () => {
  const refusal = (status: number, detail: unknown) => new ApiError(`HTTP ${status}`, status, 'Refused', { detail });

  it('puts the reasons of a 422 on the named nodes and opens Issues', async () => {
    const detail = { message: 'The workflow is not valid: fix these before running it', ...unknownParameter };
    const editor = host(async () => ({ valid: true, errors: [] }), async () => { throw refusal(422, detail); });
    await expect(submitWorkflowRun({ workflow, mode: 'local' }, editor)).resolves.toEqual([]);
    expect(rows()).toEqual([['a', 'value', 'Align reads', "refers to an unknown parameter 'depth'"]]);
    expect(getNotificationsSnapshot().map(item => [item.tone, item.message])).toEqual([
      ['warning', "Align reads: refers to an unknown parameter 'depth'"],
    ]);
    flushLogs();
    expect(store.get(logsAtom)).toEqual([]);
  });

  it('is told in the engine\'s words when it names no node', async () => {
    const detail = { message: 'Generated registry definitions require an executable binding before running', blockers: ['bio.tools/x: cannot run'] };
    const editor = host(async () => ({ valid: true, errors: [] }), async () => { throw refusal(400, detail); });
    await submitWorkflowRun({ workflow, mode: 'local' }, editor);
    expect(getNotificationsSnapshot()[0]).toMatchObject({ tone: 'error', message: `${detail.message}: bio.tools/x: cannot run` });
  });

  it('stops quietly when nobody pressed Run, with the rows in place', async () => {
    const editor = host(async () => unknownParameter);
    await submitWorkflowRun({ workflow, mode: 'local', trigger: 'auto' }, editor);
    expect(editor.submit).not.toHaveBeenCalled();
    expect(rows()).toHaveLength(1);
    expect(getNotificationsSnapshot()).toEqual([]);
  });

  it.each([
    ['422', refusal(422, { message: 'Not valid', errors: ['one', 'two', 'three', 'four'] }), 'Not valid: one; two; three'],
    ['400 blocked', refusal(400, { message: 'Blocked', blockers: ['x: cannot run'] }), 'Blocked: x: cannot run'],
    ['400 semantics', refusal(400, { message: 'Workflow violates semantic contracts', semantics: { violations: [
      { edge_id: 'e', producer_node: 'sort', consumer_node: 'call', dimension: 'sort_order', required_value: 'coordinate', observed_value: 'name' },
    ] } }), "Workflow violates semantic contracts: 'call' needs sort_order coordinate, and 'sort' gives name"],
    ['400 text', refusal(400, 'Invalid run id'), 'Invalid run id'],
    ['500', new ApiError('HTTP 500 Server Error', 500, 'Server Error', null), 'HTTP 500 Server Error'],
  ])('reads a %s answer', (_name, err, text) => {
    expect(refusalText(err)).toBe(text);
  });
});

describe('a run that failed inside a subgraph', () => {
  const inner = { id: 'math', type: 'align', position: [0, 0], params: {} };
  const host = { id: 'sub', type: 'subgraph', position: [0, 0], params: { workflow: { nodes: [inner], edges: [] } } };
  const nested = { ...workflow, nodes: [host] } as unknown as Workflow;
  const failed = (failed_inside?: { node_id: string; path: string[] }) => ({
    run_id: 'r1', status: 'error', workflow_name: 'Calc', node_outputs: {}, execution_plan: [], previews: {}, artifacts: {},
    node_statuses: [{ node_id: 'sub', status: 'error', error: 'boom', failed_inside }],
  }) as RunRecord;

  it('is listed at the step that failed there, so that Locate finds it', () => {
    expect(runIssues(failed({ node_id: 'math', path: ['sub'] }), nested, objectInfo)).toMatchObject([
      { id: 'run:r1:sub', nodeId: 'math', path: ['sub'], title: 'Align reads' },
    ]);
  });

  it('is listed at the subgraph node when the step is not known, or no longer there', () => {
    for (const run of [failed(), failed({ node_id: 'deleted', path: ['sub'] })]) {
      const [issue] = runIssues(run, nested, objectInfo);
      expect(issue).toMatchObject({ nodeId: 'sub' });
      expect(issue.path).toBeUndefined();
    }
  });
});
