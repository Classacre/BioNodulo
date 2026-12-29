// An address a step cannot fetch, as a row of the issue list. The sentences
// are the engine's own: tests/test_unfetchable_addresses.py asserts that
// validation writes exactly those of the fixture both sides read.
import { render } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { createElement } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { NodeError } from '@bionodulo/contract';
import messages from '../../../tests/fixtures/address_messages.json';
import rawMetadata from '../../../bionodulo/nodes/node_metadata.json';
import NodeIssueMark from '../features/issues/NodeIssueMark';
import { publishEngineErrors, type EngineErrors } from '../features/issues/engineIssues';
import { blockerCountAtom, engineIssuesAtom, issueSourcesAtom, issuesAtom, issuesForNodeAtomFamily, recheckGraph } from '../features/issues/issuesStore';
import { submitWorkflowRun, type RunSubmissionHost } from '../features/runs/runSubmission';
import { normalizeObjectInfo } from '../hooks/data/useObjectInfo';
import i18n, { setLanguage } from '../i18n';
import { dismissAllNotifications, getNotificationsSnapshot } from '../state/notifications';
import { setRuns } from '../state/runs';
import type { Workflow, WorkflowNode } from '../types';

interface Message {
  name: string;
  workflow: { nodes: unknown[] };
  node: string;
  /** Null for a warning. */
  code: string | null;
  input: string | null;
  scheme: string;
  message: string;
}

const store = getDefaultStore();
const catalogue = normalizeObjectInfo(rawMetadata);
const cases = messages as Message[];

const wf = (nodes: unknown[]): Workflow => ({
  id: 'wf', version: '2.0', app: 'bionodulo', name: 'W', description: '', edges: [], outputs: {},
  nodes: nodes.map(node => ({ position: [0, 0], ...node as object })) as unknown as WorkflowNode[],
});
const errorOf = ({ message, input }: Message): NodeError => (
  { code: 'missing_required_value', message, ...(input ? { input } : {}) }
);
const answerTo = (found: readonly Message[]) => {
  const errors = found.filter(entry => entry.code);
  return {
    valid: errors.length === 0, errors: errors.map(entry => entry.message), graph_errors: [],
    node_errors: Object.fromEntries(errors.map(entry => [entry.node, [errorOf(entry)]])),
    warnings: found.filter(entry => !entry.code).map(entry => entry.message),
  } satisfies EngineErrors & { valid: boolean; errors: string[] };
};
function show(workflow: Workflow) {
  store.set(issueSourcesAtom, { workflow, objectInfo: catalogue, resolveReport: null, localHost: false, hostChecks: false });
  recheckGraph(workflow, catalogue);
}
const engineRows = () => store.get(issuesAtom).filter(issue => issue.message.key.startsWith('issues.address') || issue.message.key === 'issues.engine');
const text = () => engineRows().map(issue => `${issue.title}: ${i18n.t(issue.message.key, issue.message.values)}`);

beforeEach(async () => {
  await setLanguage('en');
  store.set(engineIssuesAtom, { workflowId: null, found: [] });
});
afterEach(async () => {
  await setLanguage('en');
  dismissAllNotifications();
  setRuns([]);
});

const ROWS: Record<string, [en: string, es: string]> = {
  'an s3 address in an input step': [
    'Input File: File holds an address that begins with s3://, which this step cannot fetch: it fetches http, https and ftp. Use S3 Download in its place.',
    'Input File: Contiene una dirección que empieza por s3:// en File, y este paso no puede descargarla: descarga http, https y ftp. Usa S3 Download en su lugar.',
  ],
  'a web address in an input step set to read a local file': [
    'Input File: File holds an address that begins with http://, which this step reads as a path on the computer: its source is set to a file there. Set the source to a web address, or choose a file.',
    'Input File: Contiene una dirección que empieza por http:// en File, y este paso la lee como una ruta en el ordenador: su origen está puesto en un archivo de ahí. Cambia el origen a una dirección web, o elige un archivo.',
  ],
  'a file address in an input step': [
    'Input File: File holds an address that begins with file://, which this step cannot fetch: it fetches http, https and ftp. Choose a file or give an https address.',
    'Input File: Contiene una dirección que empieza por file:// en File, y este paso no puede descargarla: descarga http, https y ftp. Elige un archivo o indica una dirección https.',
  ],
  'another address an input step cannot fetch': [
    'Input FASTQ: Reads holds an address that begins with gs://, which this step cannot fetch: it fetches http, https and ftp. Choose a file or give an https address.',
    'Input FASTQ: Contiene una dirección que empieza por gs:// en Reads, y este paso no puede descargarla: descarga http, https y ftp. Elige un archivo o indica una dirección https.',
  ],
  'an address in a text that lists files': [
    'Campaign Config Builder: Targets holds an address that begins with https://, which this step cannot fetch: it opens files only. Name files it can open.',
    'Campaign Config Builder: Contiene una dirección que empieza por https:// en Targets, y este paso no puede descargarla: solo abre archivos. Indica archivos que pueda abrir.',
  ],
  'an address in a tool step': [
    'Samtools Faidx: Reference holds an address that begins with https://, which most tools cannot open. Put Input File, or the input step for this kind of file, in front of it and link the two.',
    'Samtools Faidx: Contiene una dirección que empieza por https:// en Reference, y la mayoría de las herramientas no puede abrirla. Pon delante Input File, o el paso de entrada para este tipo de archivo, y enlaza los dos.',
  ],
  'an s3 address in a tool step': [
    'Samtools Faidx: Reference holds an address that begins with s3://, which most tools cannot open. Put S3 Download in front of it and link the two.',
    'Samtools Faidx: Contiene una dirección que empieza por s3:// en Reference, y la mayoría de las herramientas no puede abrirla. Pon delante S3 Download y enlaza los dos.',
  ],
  'an address two subgraphs deep': [
    'Quality: Patient reads: File holds an address that begins with s3://, which this step cannot fetch: it fetches http, https and ftp. Use S3 Download in its place.',
    'Quality: Contiene una dirección que empieza por s3:// en Patient reads: File, y este paso no puede descargarla: descarga http, https y ftp. Usa S3 Download en su lugar.',
  ],
  'an address in a tool step inside a subgraph': [
    'Quality: Samtools Faidx: Reference holds an address that begins with https://, which most tools cannot open. Put Input File, or the input step for this kind of file, in front of it and link the two.',
    'Quality: Contiene una dirección que empieza por https:// en Samtools Faidx: Reference, y la mayoría de las herramientas no puede abrirla. Pon delante Input File, o el paso de entrada para este tipo de archivo, y enlaza los dos.',
  ],
};

describe('an address a step cannot fetch', () => {
  it.each(cases.map(entry => [entry.name, entry] as const))('is a row of its own: %s', async (name, entry) => {
    const workflow = wf(entry.workflow.nodes);
    show(workflow);

    const blockers = publishEngineErrors(workflow, answerTo([entry]));

    const [en, es] = ROWS[name];
    expect(text()).toEqual([en]);
    expect(engineRows()).toEqual([expect.objectContaining({ kind: 'value', severity: entry.code ? 'blocker' : 'warning', nodeId: entry.node })]);
    expect(store.get(issuesForNodeAtomFamily(entry.node))).toEqual(expect.arrayContaining(engineRows()));
    expect(blockers).toEqual(entry.code ? engineRows() : []);
    await setLanguage('es');
    expect(text()).toEqual([es]);
  });

  it('marks the node, a warning more quietly, and an error alone when the node has both', () => {
    const [input, tool] = [cases[0], cases.find(entry => entry.name === 'an address in a tool step')!];
    const both = { ...tool, node: input.node, message: tool.message.replace("'index'", "'reads'") };
    const mark = (found: readonly Message[], nodeId: string) => {
      const workflow = wf(found.flatMap(entry => entry.workflow.nodes));
      show(workflow);
      publishEngineErrors(workflow, answerTo(found));
      const { container, unmount } = render(createElement(NodeIssueMark, { nodeId }));
      const shown = container.querySelector<HTMLElement>('.bio-node-issue-mark');
      const seen = shown && [shown.dataset.severity, shown.title];
      unmount();
      return seen;
    };
    expect(mark([tool], 'index')).toEqual(['warning', expect.stringContaining('most tools cannot open')]);
    expect(mark([input, both], 'reads')).toEqual(['blocker', expect.stringMatching(/^File holds .* Use S3 Download in its place\.$/)]);
    expect(mark([tool, input], 'reads')).toEqual(['blocker', expect.any(String)]);
  });

  it('goes away when the value is changed', () => {
    for (const entry of cases) {
      const workflow = wf(entry.workflow.nodes);
      show(workflow);
      publishEngineErrors(workflow, answerTo([entry]));
      expect(engineRows()).toHaveLength(1);
      const [first] = workflow.nodes;
      show({ ...workflow, nodes: [{ ...first, params: { ...first.params, fixed: true } }] });
      expect(engineRows(), entry.name).toEqual([]);
    }
  });

  it('is told apart by its scheme when one list holds two', () => {
    const gs = cases.find(entry => entry.name === 'another address an input step cannot fetch')!;
    const ftps = { ...gs, message: gs.message.replace('gs://', 'ftps://') };
    const workflow = wf(gs.workflow.nodes);
    show(workflow);
    const blockers = publishEngineErrors(workflow, { node_errors: { [gs.node]: [errorOf(gs), errorOf(ftps)] } });
    expect(blockers).toHaveLength(2);
    expect(engineRows()).toHaveLength(2);
  });

  it('is shown as the engine words it when the sentence is another one or names no node of the workflow', () => {
    const [s3] = cases;
    const workflow = wf(s3.workflow.nodes);
    show(workflow);
    const other = { ...errorOf(s3), message: "Node 'reads' (input_file): 'file' holds an address that begins with s3://, which is new." };
    publishEngineErrors(workflow, { node_errors: { reads: [other] } });
    expect(text()).toEqual(["Input File: 'file' holds an address that begins with s3://, which is new."]);

    const tool = cases.find(entry => entry.name === 'an address in a tool step')!;
    publishEngineErrors(workflow, { warnings: [tool.message, 'Self-loop on node \'reads\''] });
    expect(engineRows()).toEqual([]);
  });
});

describe('Run with such an address', () => {
  const byName = (name: string) => cases.find(entry => entry.name === name)!;
  const s3 = byName('an s3 address in an input step');
  const tool = byName('an address in a tool step');

  /** The editor as Validate leaves it: what the engine found is listed, and its answer handed on. */
  function press(found: readonly Message[]) {
    const workflow = wf(found.flatMap(entry => entry.workflow.nodes));
    show(workflow);
    const submit = vi.fn(async () => ({ run_id: 'run-1', status: 'pending' }));
    const host = {
      editorMode: false, objectInfo: catalogue, submit, resolve: vi.fn(async () => ({ execution_ready: true })),
      validate: vi.fn(async (open: Workflow) => {
        const answer = answerTo(found);
        publishEngineErrors(open, answer);
        return answer;
      }),
      cloudRuns: { poll: vi.fn(), rememberSource: vi.fn(), reconcileSubmission: vi.fn() },
    } as unknown as RunSubmissionHost;
    return submitWorkflowRun({ workflow, mode: 'local' }, host).then(started => ({ started, submit }));
  }

  it('stops at an address its step is sure to fail on, and points to S3 Download', async () => {
    const { started, submit } = await press([s3]);
    expect(started).toEqual([]);
    expect(submit).not.toHaveBeenCalled();
    expect(getNotificationsSnapshot()[0]).toMatchObject({ title: 'Fix 1 issue before running', message: ROWS[s3.name][0] });
  });

  it('starts although a tool step holds one, which stays listed and is not counted as a blocker', async () => {
    const { started } = await press([tool]);
    expect(started).toEqual(['run-1']);
    expect(text()).toEqual([ROWS[tool.name][0]]);
    expect(store.get(blockerCountAtom)).toBe(0);
  });

  it('counts and shows only the error when another step has a warning', async () => {
    await press([tool, s3]);
    expect(getNotificationsSnapshot()[0]).toMatchObject({ title: 'Fix 1 issue before running', message: ROWS[s3.name][0] });
    expect(engineRows().map(issue => issue.severity).sort()).toEqual(['blocker', 'warning']);
  });
});
