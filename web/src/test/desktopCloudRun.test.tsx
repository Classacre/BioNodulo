// Run on cloud in the desktop app, from the press to the files on this
// computer: the question that names what leaves it, the upload, the run and its
// results, Stop on the way, and what the website refuses. The editor's hooks,
// its API clients, the question and the Runs panel are the real ones; the app's
// own backend, the website and the storage are played by the test, which writes
// down every request.
import { act, fireEvent, render, renderHook, screen, within } from '@testing-library/react';
import { getDefaultStore, useAtomValue } from 'jotai';
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { WebsiteApiError } from '../api/website';
import { configureWebsiteApi } from '../api/session';
import { clearToken, setAuthUser, setToken } from '../auth/authStorage';
import RunButton from '../components/layout/RunButton';
import RunsDrawer from '../components/layout/RunsDrawer';
import { ConfirmDialogHost } from '../components/ui';
import { stopActiveRun } from '../commands/definitions/runControl';
import { forgetComputeTerms } from '../features/cloudRuns/computeRates';
import { useCloudRunMonitor } from '../features/cloudRuns/useCloudRunMonitor';
import { runFeedback, runToastId } from '../features/runFeedback/runFeedback';
import { ownRunIdsAtom } from '../features/runs/runOwnership';
import { useRunControls } from '../features/runs/useRunControls';
import { useCloudConfig } from '../hooks/cloud/useCloudConfig';
import { useWorkflow } from '../hooks/workflow/useWorkflow';
import i18n, { setLanguage } from '../i18n';
import { authUserAtom, cloudConfigAtom, computeRatesAtom, computeSpecAtom } from '../state/appAtoms';
import { getDialogSnapshot, resolveDialog } from '../state/dialogs';
import { flushLogs, logsAtom, setLogs } from '../state/logs';
import { dismissAllNotifications, getNotificationsSnapshot } from '../state/notifications';
import { batchCountAtom, runSubmittingAtom, runUploadingAtom } from '../state/runAtoms';
import { getRuns, setRuns } from '../state/runs';
import { transfersAtom } from '../state/transfers';
import type { ObjectInfo, Workflow, WorkflowNode } from '../types';
import { OFFLINE_RATES } from '../utils/computeSpec';
import { installTestCommands } from './helpers/commands';
import { workflow as makeWorkflow } from './helpers/roomHost';

vi.mock('../state/logging', () => ({ logError: vi.fn() }));

const WEBSITE = 'https://website.test';
const STORAGE = 'https://storage.test';
const RUN = 'f3c1d6a0-2b1e-4c8e-9a51-0d6c2f1e8b7a';
const ROW = 'cloud-row-1';
const ada = { id: 'user_ada', name: 'Ada', color: '#123456', kind: 'account' as const };
const store = getDefaultStore();
const realTimeout = globalThis.setTimeout;

const catalogue = {
  input_file: { display_name: 'Input File', category: 'input', input_types: { required: { file: { type: 'FILE' } } } },
  s3_download: {
    display_name: 'S3 Download', category: 'tools',
    input_types: { required: {}, optional: { secret_key: { type: 'STRING' }, url: { type: 'STRING' } } },
  },
  index_reads: { display_name: 'Index Reads', category: 'tools', input_types: { required: { reads: { type: 'DIRECTORY' } } } },
  either_way: { display_name: 'Either Way', category: 'tools', input_types: { required: { source: { type: 'FILE|DIRECTORY' } } } },
} as unknown as ObjectInfo;
const input = (id: string, file: string): WorkflowNode => ({ id, type: 'input_file', position: [0, 0], params: { file } });
const secret: WorkflowNode = { id: 's3', type: 's3_download', position: [0, 0], params: { secret_key: 'hunter2-hunter2' } };

interface Sent { method: string; path: string; site: 'app' | 'website' | 'storage'; body: Record<string, unknown> }
let sent: Sent[] = [];
/** The files of the workspace, by path, with their sizes. */
let workspace: Record<string, number> = {};
/** The folders of the workspace. */
let folders: string[] = [];
/** What stands in the cloud, by key. */
let cloudKeys: string[] = [];
/** Answers that replace the usual one, by "METHOD path". */
let answers: Record<string, (body: Record<string, unknown>) => Response | Promise<Response>> = {};
let runStatus = 'running';
/** How far a relayed transfer is; one that is 'active' goes on until the test lets it end. */
let transferStatus: 'active' | 'done' = 'done';

const ok = (data: unknown) => Response.json({ success: true, data });
const refuse = (status: number, error: string, more: object = {}) => Response.json({ success: false, error, ...more }, { status });
const OUTPUT = { key: `t1/${RUN}/qc/report.html`, name: 'qc/report.html', size: 5, sha256: 'a'.repeat(64), contentType: 'text/html' };

function answerApp(method: string, path: string, query: URLSearchParams, body: Record<string, unknown>): Response {
  if (path === '/api/config') {
    return Response.json({
      editorMode: false, user: null, team: null, accountUrl: WEBSITE, clerkPublishableKey: null, oauth: null, tunnelGuest: false,
    });
  }
  if (path === '/api/workspace/download') {
    const size = workspace[query.get('path') ?? ''];
    return size === undefined ? Response.json({ detail: 'File not found' }, { status: 404 })
      : new Response(null, { headers: { 'Content-Length': String(size) } });
  }
  if (path === '/api/workspace/files') {
    const at = query.get('path') ?? '';
    if (!(at in workspace || folders.includes(at))) return Response.json({ detail: `Path not found: '${at}'` }, { status: 404 });
    const inside = [...Object.keys(workspace), ...folders]
      .filter(name => name.startsWith(`${at}/`))
      .map(name => name.slice(at.length + 1).split('/')[0]);
    return Response.json({ path: at, entries: [...new Set(inside)].map(name => ({ name })) });
  }
  if (path === '/api/workflow/validate') return Response.json({ valid: true, errors: [], preflight: { cloud_missing_files: [] } });
  if (path === '/api/workspace/cloud-upload') return Response.json({ transfer_id: 'up', total: body.expected_size });
  if (path === '/api/workspace/cloud-download') return Response.json({ transfer_id: 'down', save_path: 'x' });
  if (path.startsWith('/api/workspace/cloud-transfer/')) {
    const download = [...sent].reverse().find(request => request.path === '/api/workspace/cloud-download')?.body;
    return Response.json({
      status: transferStatus, loaded: 5, total: 5,
      ...(path.endsWith('/down') ? { save_path: `cloud-downloads/${String(download?.folder)}/report.html` } : {}),
    });
  }
  if (path === '/api/runs' && method === 'POST') return Response.json({ run_id: 'local-1', status: 'pending' });
  if (path === '/api/manager/resolve') return Response.json({ execution_ready: true });
  return Response.json({});
}

function answerWebsite(method: string, path: string, body: Record<string, unknown>): Response {
  if (path === '/api/me') return ok({ id: 'db-ada', clerkUserId: ada.id, name: 'Ada', email: 'ada@example.test', team: { id: 't1', name: 'Lab', clerkOrgId: null } });
  if (path === '/api/billing/estimate') return Response.json({ rates: { ...OFFLINE_RATES, creditPerVcpuSecond: 0.002 }, plan: 'team', caps: null });
  if (path === '/api/files/presign') return ok({ key: `uploads/t1/9f__${String(body.filename)}`, url: `${STORAGE}/${String(body.filename)}`, method: 'PUT' });
  if (path === '/api/files/complete') return ok({ key: body.key });
  if (path === '/api/files/verify') return ok({ keys: (body.keys as string[]).filter(key => cloudKeys.includes(key)) });
  if (path === '/api/workflows' && method === 'POST') return ok({ id: ROW, createdAt: '2026-12-20T10:00:00.000Z', updatedAt: '2026-12-20T10:00:00.000Z' });
  if (path === '/api/runs' && method === 'POST') return ok({ runId: RUN, status: 'queued' });
  if (path === `/api/runs/${RUN}/outputs`) return ok({ outputs: [{ ...OUTPUT, url: `${STORAGE}/report.html` }] });
  if (path === `/api/runs/${RUN}/cancel`) return ok({ runId: RUN, status: 'cancelled' });
  if (path === `/api/runs/${RUN}/events`) {
    return ok({ events: runStatus === 'completed' ? [
      { seq: 1, type: 'node_start', createdAt: '2026-12-20T10:01:00.000Z', payload: { run_id: RUN, node_id: 'a', node_type: 'input_file' } },
      { seq: 2, type: 'node_complete', createdAt: '2026-12-20T10:01:01.000Z', payload: { run_id: RUN, node_id: 'a' } },
    ] : [] });
  }
  if (path === `/api/runs/${RUN}`) {
    return Response.json({
      id: RUN, workflowId: ROW, status: runStatus, logs: '', logsLength: 0, mine: true, workflowContext: null, createdAt: null,
      errorMessage: null, completedAt: runStatus === 'completed' ? '2026-12-20T10:02:00.000Z' : null, durationMs: null,
      creditsUsed: runStatus === 'completed' ? 3 : null, outputLocation: null,
    });
  }
  if (path === '/api/runs') return ok([]);
  return refuse(404, `No answer for ${path}`);
}

/** Lets time pass until `done`, with the code that loads on first use and the answers coming in between. */
async function until(done: () => unknown, what = 'the awaited state'): Promise<void> {
  for (let turn = 0; turn < 600; turn += 1) {
    if (done()) return;
    await act(async () => {
      await vi.advanceTimersByTimeAsync(100);
      await new Promise(resolve => { realTimeout(resolve, turn < 50 ? 0 : 10); });
    });
  }
  throw new Error(`Waited in vain for ${what}. Asked: ${asked().join(', ')}. Said: ${JSON.stringify(said())}`);
}
const passes = async (ms: number) => { const end = Date.now() + ms; await until(() => Date.now() >= end); };

const asked = () => sent.map(({ method, path }) => `${method} ${path}`);
const askedFor = (line: string) => sent.filter(({ method, path }) => `${method} ${path}` === line);
const said = () => getNotificationsSnapshot().map(({ tone, title, message }) => [tone, title, message]);
const consoleLines = () => { flushLogs(); return store.get(logsAtom).map(entry => entry.message); };
const question = () => getDialogSnapshot()[0];
/** What the open question says, a line for each paragraph. */
function questionText(): string[] {
  const view = render(<div>{question().message}</div>);
  const lines = [...view.container.querySelectorAll('p')].map(line => line.textContent ?? '');
  view.unmount();
  return lines;
}
const answer = (yes: boolean) => act(async () => { resolveDialog(question().id, yes); });
/** Everything that takes bytes or names of this computer out of it, or starts a run. */
const leaving = () => asked().filter(line => /^(PUT|POST) \/api\/(files\/(presign|complete)|workflows.*|runs|workspace\/cloud-upload.*)$/.test(line));

let editor: { current: ReturnType<typeof useEditor> };
let close = () => {};

/** The hooks of App.tsx a run in the cloud goes through, wired as there. */
function useEditor() {
  const { cloudConfig, editorMode } = useCloudConfig();
  const tabs = useWorkflow();
  const user = useAtomValue(authUserAtom);
  const cloudRuns = useCloudRunMonitor({
    editorMode, cloudConfig, cloudInviteSession: null, cloudLogsKey: null, activeWorkflow: tabs.activeWorkflow, t: i18n.t,
  });
  const runs = useRunControls({
    editorMode, objectInfo: catalogue, workflow: tabs.activeWorkflow,
    submission: { validate: tabs.validate, resolve: tabs.resolve, submit: tabs.submitRun },
    cloudRuns, openCloudWorkflow: tabs.openCloudWorkflow, addWorkflow: tabs.addWorkflow, canvasRef: { current: null }, nodeNames: new Map(),
    t: i18n.t,
    cloudAccount: { signedIn: user?.kind === 'account', configured: Boolean(cloudConfig?.accountUrl), signInDialog: null },
  });
  return { tabs, runs };
}

/** The desktop app with this workflow open and Ada signed in. */
async function open(nodes: WorkflowNode[], more: Partial<Workflow> = {}): Promise<Workflow> {
  const view = renderHook(() => useEditor());
  editor = view.result;
  close = view.unmount;
  await until(() => store.get(cloudConfigAtom)?.accountUrl, 'the configuration');
  let id = '';
  act(() => { id = editor.current.tabs.addWorkflow(makeWorkflow('wf-1', 'Trim and QC', nodes, more)); });
  sent = [];
  return editor.current.tabs.workflows.find(wf => wf.id === id)!;
}

/** Presses Run on cloud; the returned function says whether the press is over. */
function press(): () => boolean {
  let over = false;
  act(() => { void editor.current.runs.runOnCloud().then(() => { over = true; }); });
  return () => over;
}

beforeAll(async () => {
  // Loaded before the clock is the test's.
  await Promise.all([
    import('../features/runs/pollCloudRun'), import('../features/runs/desktopInputs'), import('../features/runs/cloudRunTrouble'),
    import('../features/runs/cloudRunTarget'),
  ]);
});

beforeEach(async () => {
  await setLanguage('en');
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'Date'] });
  vi.setSystemTime(Date.parse('2026-12-20T10:00:00Z'));
  vi.spyOn(document, 'hidden', 'get').mockReturnValue(false);
  sent = [];
  answers = {};
  workspace = {};
  folders = [];
  cloudKeys = [];
  runStatus = 'running';
  transferStatus = 'done';
  setToken('ACCOUNT');
  setAuthUser(ada);
  store.set(authUserAtom, ada);
  store.set(computeSpecAtom, { kind: 'custom', vcpu: 2, ramGb: 8 });
  store.set(computeRatesAtom, OFFLINE_RATES);
  store.set(batchCountAtom, 1);
  forgetComputeTerms();
  vi.stubGlobal('fetch', vi.fn(async (target: RequestInfo | URL, init: RequestInit = {}) => {
    const url = new URL(String(target), 'http://localhost');
    const method = init.method ?? 'GET';
    const site = url.origin === WEBSITE ? 'website' : url.origin === STORAGE ? 'storage' : 'app';
    const body = typeof init.body === 'string' ? JSON.parse(init.body) as Record<string, unknown> : {};
    sent.push({ method, path: url.pathname, site, body });
    const own = site === 'storage' ? undefined : answers[`${method} ${url.pathname}`];
    if (own) return own(body);
    return site === 'website' ? answerWebsite(method, url.pathname, body) : answerApp(method, url.pathname, url.searchParams, body);
  }));
});

afterEach(async () => {
  while (getDialogSnapshot().length > 0) await answer(false);
  transferStatus = 'done';
  await until(() => !store.get(runSubmittingAtom), 'the end of the press');
  close();
  close = () => {};
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  configureWebsiteApi(null);
  clearToken();
  localStorage.clear();
  runFeedback.reset();
  dismissAllNotifications();
  setRuns([]);
  setLogs([]);
  store.set(transfersAtom, []);
  store.set(ownRunIdsAtom, new Set<string>());
  store.set(authUserAtom, null);
  store.set(cloudConfigAtom, null);
});

describe('before anything leaves this computer', () => {
  it('one question names the files with their sizes, the machine and its price, and what is stored', async () => {
    workspace = { 'data/reads_1.fastq.gz': 1_288_490_189, 'data/patient.csv': 2048 };
    await open([input('a', 'data/reads_1.fastq.gz'), input('b', 'data/patient.csv')]);
    press();
    await until(question, 'the question');
    expect(leaving()).toEqual([]);
    expect(question().title).toBe("Run 'Trim and QC' on BioNodulo Cloud?");
    expect(question().confirmLabel).toBe('Upload and run');
    // The price by the rate the website answered: 2 vCPU x 0.002 x 3600.
    expect(questionText()).toEqual([
      "These files are uploaded to your team's cloud files: data/reads_1.fastq.gz (1.2 GB), data/patient.csv (2.0 KB). 1.2 GB in all.",
      'Machine: 2 vCPU / 8 GB, 14 credits per hour. You pay by the second from the moment your machine has started until it is switched off, also when you cancel. Looking for a machine is free.',
      'The workflow is stored in your cloud account, with the paths of these files as they stand in its steps.',
    ]);
    await passes(5_000);
    expect(leaving()).toEqual([]);
  });

  it('names eight files and counts the rest, and a file two texts name once', async () => {
    const paths = Array.from({ length: 12 }, (_, index) => `data/s${index + 1}.csv`);
    workspace = Object.fromEntries(paths.map(path => [path, 1024]));
    await open([...paths.map((path, index) => input(`n${index}`, path)), input('again', 'data/s1.csv ')]);
    press();
    await until(question, 'the question');
    const [files] = questionText();
    expect(files).toContain('data/s8.csv (1.0 KB) and 4 more. 12');
    expect(files).not.toContain('s9.csv');
    expect(files.match(/data\/s1\.csv/g)).toHaveLength(1);
  });

  it('asks about a password also without files, and names its step and field, never its value', async () => {
    await open([secret]);
    press();
    await until(question, 'the question');
    expect(question().confirmLabel).toBe('Run');
    const lines = questionText();
    expect(lines.slice(1)).toEqual([
      'The workflow is stored in your cloud account.',
      'It holds a password (S3 Download: Secret key), which is sent with it.',
    ]);
    expect(lines.join()).not.toContain('hunter2');
    expect(leaving()).toEqual([]);
    await answer(true);
    await until(() => getRuns().length > 0, 'the run');
    expect(askedFor('POST /api/files/presign')).toEqual([]);
  });

  it('names a password in the parameters of a workflow inside subgraphs, at every depth', async () => {
    const key: WorkflowNode = { id: 's3', type: 's3_download', position: [0, 0], params: { secret_key: '{{aws_secret_key}}' } };
    const subgraph = (id: string, title: string, nodes: WorkflowNode[], parameters: unknown): WorkflowNode => (
      { id, type: 'subgraph', position: [0, 0], ui: { title }, params: { workflow: { nodes, edges: [], parameters } } } as WorkflowNode
    );
    const inner = subgraph('in', 'Fetch', [key], [{ name: 'aws_secret_key', type: 'STRING', default: 'hunter2-hunter2' }]);
    await open([subgraph('out', 'Prepare', [inner], [
      { name: 'db_password', type: 'STRING', value: 'hunter3-hunter3' }, { name: 'api_token', type: 'STRING', default: '' }, { name: 'threads', type: 'INT', default: 4 },
    ])]);
    press();
    await until(question, 'the question');
    const text = questionText().join();
    expect(text).toContain('(Prepare / Fetch: Aws secret key, Prepare: Db password)');
    expect(text).not.toMatch(/hunter/);
    expect(leaving()).toEqual([]);
  });

  it('names the parameter a hidden field points at, whatever that parameter is called', async () => {
    // The field says it holds a secret, the parameter's own name says nothing:
    // only the reference between them tells that a password is sent.
    const key: WorkflowNode = { id: 's3', type: 's3_download', position: [0, 0], params: { secret_key: '{{foo}}' } };
    const holder = {
      id: 'in', type: 'subgraph', position: [0, 0], ui: { title: 'Fetch' },
      params: { workflow: { nodes: [key], edges: [], parameters: [
        { name: 'foo', type: 'STRING', value: 'hunter4-hunter4' }, { name: 'bar', type: 'STRING', default: '' },
      ] } },
    } as WorkflowNode;
    await open([holder]);
    press();
    await until(question, 'the question');
    const text = questionText().join();
    expect(text).toContain('It holds a password (Fetch: Foo), which is sent with it.');
    expect(text).not.toContain('Bar');
    expect(text).not.toMatch(/hunter/);
  });

  it('starts a run without files and passwords at once', async () => {
    await open([input('a', 'https://example.org/reads.fq')]);
    press();
    await until(() => getRuns().length > 0, 'the run');
    expect(getDialogSnapshot()).toEqual([]);
    expect(leaving()).toEqual(['POST /api/workflows', 'POST /api/runs']);
  });

  it('Cancel starts nothing and reports nothing', async () => {
    workspace = { 'data/patient.csv': 2048 };
    await open([input('a', 'data/patient.csv')]);
    const over = press();
    await until(question, 'the question');
    await answer(false);
    await until(over, 'the end of the press');
    await passes(2_000);
    expect(leaving()).toEqual([]);
    expect(said()).toEqual([]);
    expect(consoleLines()).toEqual([]);
    expect(getRuns()).toEqual([]);
    expect(store.get(runSubmittingAtom)).toBe(false);
  });

  it('refuses a run with a file that is gone before it asks, and names the files inside subgraphs in the same message', async () => {
    workspace = { 'data/here.csv': 10 };
    answers['POST /api/workflow/validate'] = () => Response.json({ valid: true, preflight: { cloud_missing_files: [
      { node: 'sub/x', titles: ['Prepare', 'Input File'], input: 'file', path: 'data/inner.csv', kind: 'file', whole_value: true },
      { node: 'a', titles: ['Input File'], input: 'file', path: 'data/gone.csv', kind: 'file', whole_value: true },
    ] } });
    await open([input('a', 'data/gone.csv'), input('b', 'data/here.csv')]);
    const over = press();
    await until(over, 'the end of the press');
    expect(askedFor('POST /api/workflow/validate')[0].body.cloud_run).toEqual({ parameters: {}, uploaded: ['data/here.csv'] });
    expect(getDialogSnapshot()).toEqual([]);
    expect(leaving()).toEqual([]);
    const [[tone, title, message]] = said();
    expect([tone, title]).toEqual(['error', 'Cloud run failed']);
    expect(message).toContain("'data/inner.csv' in Prepare / Input File, field File; 'data/gone.csv' in Input File, field File.");
    expect(String(message).match(/gone\.csv/g)).toHaveLength(1);
  });
});

describe('a cloud file on the canvas', () => {
  const KEY = 'uploads/t1/1a__patient.csv';

  it('is used as it is: nothing is asked or uploaded, and the run names its key', async () => {
    cloudKeys = [KEY];
    await open([input('a', KEY)]);
    press();
    await until(() => getRuns().length > 0, 'the run');
    expect(leaving()).toEqual(['POST /api/workflows', 'POST /api/runs']);
    expect(askedFor('POST /api/files/verify')[0].body).toEqual({ keys: [KEY] });
    expect(askedFor('POST /api/runs')[0].body.inputs).toEqual({ artifacts: { [KEY]: { uploadKey: KEY, kind: 'file' } } });
  });

  it('is a file of the workspace when one is there under that name, and is asked about and sent', async () => {
    workspace = { 'uploads/pasted.png': 5 };
    await open([input('a', 'uploads/pasted.png')]);
    press();
    await until(question, 'the question');
    expect(questionText()[0]).toContain('uploads/pasted.png (5 B)');
    expect(askedFor('POST /api/files/verify')).toEqual([]);
  });

  it('that no longer exists is named by its file name, and nothing is started', async () => {
    await open([input('a', KEY)]);
    const over = press();
    await until(over, 'the end of the press');
    expect(leaving()).toEqual([]);
    expect(said()[0][2]).toContain("'patient.csv' in Input File, field File.");
  });

  describe('and Run on this computer', () => {
    const run = async () => { let ids: string[] | undefined; act(() => { void editor.current.runs.run().then(done => { ids = done; }); }); await until(() => ids, 'the end of the press'); return ids; };

    it('says that the file is in the cloud and how to get it, and starts nothing', async () => {
      cloudKeys = [KEY];
      await open([input('a', KEY)]);
      expect(await run()).toEqual([]);
      expect(askedFor('POST /api/runs')).toEqual([]);
      expect(said()).toEqual([['error', 'This run needs a file that is in the cloud',
        "'patient.csv' in Input File, field File. Save it to this computer first (Files, Cloud, right-click, Download) and choose the saved file in the step, or press Run on cloud."]]);
      // It says so of the file, not of the website, which is not asked.
      expect(sent.filter(request => request.site === 'website')).toEqual([]);
    });

    it('runs when the file is in the workspace, and a run of selected steps minds only what it reads', async () => {
      workspace = { [KEY]: 5, 'data/a.csv': 5 };
      await open([input('a', KEY)]);
      expect(await run()).toEqual(['local-1']);
      workspace = { 'data/a.csv': 5 };
      act(() => { editor.current.tabs.addWorkflow(makeWorkflow('wf-2', 'Two', [input('here', 'data/a.csv'), input('there', KEY)])); });
      let started: string[] | undefined;
      act(() => { void editor.current.runs.runSelected(['here']).then(ids => { started = ids; }); });
      await until(() => started, 'the run of one step');
      expect(started).toEqual(['local-1']);
      started = undefined;
      act(() => { void editor.current.runs.runSelected(['there']).then(ids => { started = ids; }); });
      await until(() => started, 'the refusal');
      expect(started).toEqual([]);
    });

    it.each([['index_reads', 'reads'], ['either_way', 'source'], ['input_file', 'file']])(
      'runs with a folder that is in the workspace, and is refused when nothing is there (%s)', async (type, name) => {
        const FOLDER = 'uploads/run1/sampleA__fastq';
        folders = [FOLDER];
        await open([{ id: 'a', type, position: [0, 0], params: { [name]: FOLDER } }]);
        expect(await run()).toEqual(['local-1']);
        expect(said().filter(([tone]) => tone === 'error')).toEqual([]);
        folders = [];
        expect(await run()).toEqual([]);
        expect(askedFor('POST /api/runs')).toHaveLength(1);
        expect(said().filter(([tone]) => tone === 'error').map(([, title]) => title)).toEqual(['This run needs a file that is in the cloud']);
      });

    // A step can name a tool index by its prefix: no file or folder has that
    // name, and the files beside it carry it (BMTagger's reference, Bowtie2).
    it('runs with an index named by its prefix, and is refused when nothing beside it carries that name', async () => {
      const INDEX = 'uploads/run1/x__idx';
      folders = [INDEX];
      workspace = { [`${INDEX}/genome.1.bt2`]: 5, [`${INDEX}/genome.2.bt2`]: 5 };
      await open([input('a', `${INDEX}/genome`)]);
      expect(await run()).toEqual(['local-1']);
      expect(said().filter(([tone]) => tone === 'error')).toEqual([]);

      workspace = {};
      expect(await run()).toEqual([]);
      expect(said().filter(([tone]) => tone === 'error').map(([, title]) => title))
        .toEqual(['This run needs a file that is in the cloud']);
    });

    it('leaves it to the engine when the listing refuses to say', async () => {
      answers['GET /api/workspace/files'] = () => Response.json({ detail: 'Permission denied' }, { status: 403 });
      await open([input('a', KEY)]);
      expect(await run()).toEqual(['local-1']);
    });

    it('is refused without a word when a queue mode started it', async () => {
      await open([input('a', KEY)]);
      let started: string[] | undefined;
      act(() => { void editor.current.runs.runAuto().then(ids => { started = ids; }); });
      await until(() => started, 'the end');
      expect(started).toEqual([]);
      expect(said()).toEqual([]);
    });
  });
});

describe('a run from the press to the files on this computer', () => {
  /** Answers the question with yes and waits for the run. */
  async function started() {
    workspace = { 'data/patient.csv': 2048 };
    const workflow = await open([input('a', 'data/patient.csv')]);
    press();
    await until(question, 'the question');
    await answer(true);
    await until(() => getRuns().length > 0, 'the run');
    return workflow;
  }

  it('uploads, stores the workflow, submits it with the key, is followed to its end and offers its outputs', async () => {
    const workflow = await started();
    expect(leaving()).toEqual([
      'POST /api/files/presign', 'POST /api/workspace/cloud-upload', 'POST /api/files/complete', 'POST /api/workflows', 'POST /api/runs',
    ]);
    expect(askedFor('POST /api/runs')[0].body).toMatchObject({
      workflowId: ROW,
      inputs: { artifacts: { 'data/patient.csv': { uploadKey: 'uploads/t1/9f__patient.csv', kind: 'file' } } },
    });
    // The window of the transfers would cover the message of the run.
    expect(store.get(transfersAtom)).toEqual([]);
    expect(getRuns()[0]).toMatchObject({ run_id: RUN, workflow_id: workflow.id, options: { cloud: true, cloudWorkflowId: ROW } });

    await until(() => getRuns()[0].status === 'running', 'the start');
    runStatus = 'completed';
    await until(() => getRuns()[0].status === 'completed' && getRuns()[0].cloud_outputs, 'the end');
    expect(getRuns()[0]).toMatchObject({ credits_used: 3, node_statuses: [expect.objectContaining({ node_id: 'a', status: 'completed' })] });
    expect(getRuns()[0].cloud_outputs?.map(output => output.name)).toEqual(['qc/report.html']);
  });

  it('is asked for on the machine the question named, whatever is chosen meanwhile', async () => {
    workspace = { 'data/patient.csv': 2048 };
    await open([input('a', 'data/patient.csv')]);
    press();
    await until(question, 'the question');
    store.set(computeSpecAtom, { kind: 'custom', vcpu: 16, ramGb: 128 });
    await answer(true);
    await until(() => getRuns().length > 0, 'the run');
    expect(askedFor('POST /api/runs')[0].body.compute).toEqual({ vcpu: 2, ramGb: 8 });
  });

  it('says where the run is found after a restart of the app, with the way there, for as long as it goes', async () => {
    await started();
    const message = () => getNotificationsSnapshot().find(item => item.id === runToastId(RUN));
    await until(message, 'the message');
    expect(message()?.message).toBe('If you restart the app, you find this run in the cloud editor: its History panel lists the latest ones. You open the cloud editor from your cloud account.');
    await until(() => String(message()?.title).startsWith('Running'), 'the progress');
    expect(message()?.message).toBe('If you restart the app, you find this run in the cloud editor: its History panel lists the latest ones. You open the cloud editor from your cloud account.');
    const opened = vi.spyOn(window, 'open').mockReturnValue(null);
    const [action] = message()!.actions;
    expect(action.label).toBe('Open cloud account');
    action.onClick('');
    expect(opened).toHaveBeenCalledExactlyOnceWith(`${WEBSITE}/dashboard`, '_blank', 'noopener,noreferrer');
    runStatus = 'completed';
    await until(() => message()?.tone === 'success', 'the end');
    expect(message()?.message).toBe('Trim and QC');
  });

  it('saves an output into a folder of the run, says where, and opens no address in the window', async () => {
    await started();
    runStatus = 'completed';
    await until(() => getRuns()[0].cloud_outputs, 'the outputs');
    const clicked = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
    render(<RunsDrawer open onClose={() => {}} />);
    fireEvent.click(screen.getByRole('button', { name: /Download qc\/report\.html/ }));
    await until(() => store.get(transfersAtom).some(transfer => transfer.direction === 'download' && transfer.status === 'done'), 'the file');
    expect(askedFor('POST /api/workspace/cloud-download')[0].body).toEqual({
      url: `${STORAGE}/report.html`, name: 'qc/report.html', folder: 'Trim and QC f3c1d6a0',
    });
    expect(store.get(transfersAtom).find(transfer => transfer.direction === 'download')?.note)
      .toBe('Saved in cloud-downloads/Trim and QC f3c1d6a0/report.html');
    expect(clicked).not.toHaveBeenCalled();
    expect(sent.filter(request => request.site === 'storage')).toEqual([]);
  });

  it('Open workflow shows its tab, and the hosted editor in the browser when that tab is closed', async () => {
    const workflow = await started();
    act(() => { editor.current.tabs.addWorkflow(makeWorkflow('wf-other', 'Other', [])); });
    expect(editor.current.tabs.activeWorkflow.name).toBe('Other');
    const opened = vi.spyOn(window, 'open').mockReturnValue(null);
    await act(async () => { await editor.current.runs.panel.onLoadRunWorkflow?.(getRuns()[0]); });
    expect(editor.current.tabs.activeWorkflow.id).toBe(workflow.id);
    expect(opened).not.toHaveBeenCalled();

    act(() => { editor.current.tabs.closeTabs([workflow.id!]); });
    dismissAllNotifications();
    await act(async () => { await editor.current.runs.panel.onRetryRun?.(getRuns()[0]); });
    expect(opened).toHaveBeenCalledExactlyOnceWith(`${WEBSITE}/build/?workflow=${ROW}`, '_blank', 'noopener,noreferrer');
    expect(said()).toEqual([]);
    expect(editor.current.tabs.workflows.map(wf => wf.name)).not.toContain('Trim and QC');
  });
});

describe('Stop', () => {
  it('while a file is uploaded: the button offers it, no other file is sent and no run is started', async () => {
    workspace = { 'data/one.csv': 10, 'data/two.csv': 10 };
    const workflow = await open([input('a', 'data/one.csv'), input('b', 'data/two.csv')]);
    transferStatus = 'active';
    const over = press();
    await until(question, 'the question');
    await answer(true);
    await until(() => askedFor('POST /api/workspace/cloud-upload').length === 1, 'the upload');
    expect(store.get(runUploadingAtom)).toBe(workflow.id);

    const commands = installTestCommands({ submittingRun: true });
    const view = render(<RunButton menuItems={[]} menuTitle="" />);
    const stop = within(view.container).getByRole('button', { name: /^Uploading files for the run/ });
    expect(stop.textContent).toContain('Stop');
    await act(async () => { fireEvent.click(stop); });
    await until(over, 'the end of the press');
    view.unmount();
    commands.dispose();

    transferStatus = 'done';
    await passes(3_000);
    expect(askedFor('POST /api/files/presign').map(request => request.body.filename)).toEqual(['one.csv']);
    expect(askedFor('POST /api/workflows')).toEqual([]);
    expect(askedFor('POST /api/runs')).toEqual([]);
    expect(said()).toEqual([['info', 'Stopped. No run was started.', 'one.csv was already on its way and still arrives in your cloud files.']]);
    expect(store.get(runUploadingAtom)).toBeNull();
  });

  it('while the run goes: the website is asked to cancel it, not this computer', async () => {
    await open([input('a', 'https://example.org/reads.fq')]);
    press();
    await until(() => getRuns()[0]?.status === 'running', 'the run');
    act(() => { void stopActiveRun(); });
    await until(() => getRuns()[0].status === 'cancelled', 'the cancel');
    expect(sent.filter(({ path }) => path.endsWith('/cancel')).map(({ site, path }) => [site, path])).toEqual([['website', `/api/runs/${RUN}/cancel`]]);
  });
});

describe('a run that does not start', () => {
  const fail = async (line: string, response: () => Response | Promise<Response>) => {
    answers[line] = response;
    await open([input('a', 'https://example.org/reads.fq')]);
    const over = press();
    await until(over, 'the end of the press');
    await passes(1_000);
    return said();
  };

  it.each([
    ['too few credits', 402, 'Insufficient credits. Buy more to run.'],
    ['the limit of the plan', 403, 'Your plan allows machines up to 8 vCPU.'],
  ])('%s: the website\'s own words', async (_case, status, words) => {
    expect(await fail('POST /api/runs', () => refuse(status, words))).toEqual([['error', 'Cloud run failed', words]]);
    expect(getRuns()).toEqual([]);
  });

  it('files the website lacks: the step and the field', async () => {
    const missing = [{ node: 'a', titles: ['Input File'], input: 'file', path: 'data/x.csv', kind: 'file', whole_value: true }];
    expect(await fail('POST /api/runs', () => refuse(422, 'Files missing', { details: { missing_files: missing } })))
      .toEqual([['error', 'The cloud does not have these files', expect.stringContaining("'data/x.csv' in Input File, field File.")]]);
  });

  it.each([
    ['no answer from the website', () => Promise.reject(new TypeError('Failed to fetch')), 'BioNodulo Cloud does not answer.'],
    ['a sign-in it does not accept', () => refuse(401, 'Unauthorized'), 'BioNodulo Cloud does not accept this sign-in. Sign out and sign in again.'],
    ['no team', () => refuse(404, 'No team'), 'This account has no team yet. Create one on the website, then try again.'],
  ])('%s, before the run is submitted', async (_case, response, words) => {
    expect(await fail('GET /api/me', response)).toEqual([['error', 'Cloud run failed', words]]);
    expect(askedFor('POST /api/runs')).toEqual([]);
  });

  it.each([
    ['refuses', () => refuse(413, 'Your plan stores files up to 5 GB.'), 'Your plan stores files up to 5 GB.'],
    ['does not answer', () => Promise.reject(new TypeError('Failed to fetch')), 'Network error'],
  ])('a file the website %s: the file and the reason', async (_case, response, reason) => {
    workspace = { 'data/patient.csv': 2048 };
    answers['POST /api/files/presign'] = response;
    await open([input('a', 'data/patient.csv')]);
    const over = press();
    await until(question, 'the question');
    await answer(true);
    await until(over, 'the end of the press');
    expect(said()).toEqual([['error', 'Cloud run failed', `Cloud upload failed for patient.csv. ${reason}`]]);
    expect(askedFor('POST /api/runs')).toEqual([]);
    expect(store.get(transfersAtom)).toEqual([expect.objectContaining({ status: 'error', error: reason })]);
  });

  it('an answer that is lost after the submission is looked for, not called a failure, and nothing is sent twice', async () => {
    answers['GET /api/runs'] = () => ok([{
      id: RUN, workflowId: ROW, workflowName: 'Trim and QC', status: 'running', createdAt: new Date().toISOString(),
      startedAt: null, completedAt: null, durationMs: null, creditsUsed: null, mine: true,
    }]);
    await fail('POST /api/runs', () => Promise.reject(new TypeError('Failed to fetch')));
    expect(said()[0].slice(0, 2)).toEqual(['warning', 'Run submission outcome unknown']);
    await until(() => getRuns().length > 0, 'the lost run');
    // With the cloud row's id beside the tab's, so Open workflow still reaches
    // the workflow once the tab it was started from is closed.
    expect(getRuns()[0]).toMatchObject({
      run_id: RUN, workflow_id: editor.current.tabs.activeWorkflow.id, options: { cloud: true, cloudWorkflowId: ROW },
    });
    expect(askedFor('POST /api/runs')).toHaveLength(1);
  });

  it('an account that changed while the files were sent: nothing is submitted', async () => {
    workspace = { 'data/patient.csv': 2048 };
    await open([input('a', 'data/patient.csv')]);
    const over = press();
    await until(question, 'the question');
    answers['POST /api/files/complete'] = () => { setAuthUser({ ...ada, id: 'user_eve' }); return ok({ key: 'uploads/t1/9f__patient.csv' }); };
    await answer(true);
    await until(over, 'the end of the press');
    expect(askedFor('POST /api/workflows')).toEqual([]);
    expect(askedFor('POST /api/runs')).toEqual([]);
    expect(said()).toEqual([['error', 'Cloud run failed',
      'You signed out or changed the account in the meantime. No run was started. Press Run on cloud again.']]);
  });

  it('an account that changed while the website accepted the run: it is said to run there, and is not listed here', async () => {
    const messages = await fail('POST /api/runs', () => { setAuthUser({ ...ada, id: 'user_eve' }); return ok({ runId: RUN, status: 'queued' }); });
    expect(messages).toEqual([['warning', 'The run was started in the account used before',
      "'Trim and QC' runs there and uses that account's credits. Sign in to that account again to follow or stop it."]]);
    expect(getRuns()).toEqual([]);
    expect(consoleLines().at(-1)).toContain('The run was started in the account used before');
  });
});

describe('a local workflow', () => {
  it('stays a local tab whatever is run, and is never turned into a cloud tab', async () => {
    await open([input('a', 'https://example.org/reads.fq')]);
    const ids = editor.current.tabs.workflows.map(wf => wf.id);
    press();
    await until(() => getRuns().length > 0, 'the run');
    expect(editor.current.tabs.workflows.map(wf => wf.id)).toEqual(ids);
    expect(() => editor.current.tabs.addCloudWorkflow(makeWorkflow(ROW, 'Trim and QC', []))).toThrow('keeps its workflows on this computer');
    expect(await editor.current.tabs.openCloudWorkflow(ROW)).toBe(false);
    expect(editor.current.tabs.workflows.map(wf => wf.id)).toEqual(ids);
    expect(asked()).not.toContain(`GET /api/workflows/${ROW}`);
  });
});

it('the question is a dialog a person can read and answer', async () => {
  workspace = { 'data/patient.csv': 2048 };
  await open([input('a', 'data/patient.csv'), secret]);
  render(<ConfirmDialogHost />);
  press();
  await until(question, 'the question');
  const dialog = screen.getByRole('dialog');
  expect(dialog.textContent).toContain("This file is uploaded to your team's cloud files: data/patient.csv (2.0 KB).");
  expect(within(dialog).getByRole('button', { name: 'Upload and run' })).toBeTruthy();
  fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }));
  await until(() => !store.get(runSubmittingAtom), 'the end of the press');
  expect(leaving()).toEqual([]);
});

it('the question is asked in Spanish', async () => {
  await setLanguage('es');
  workspace = { 'data/patient.csv': 2048 };
  await open([input('a', 'data/patient.csv'), secret]);
  press();
  await until(question, 'the question');
  expect(question().title).toBe('¿Ejecutar «Trim and QC» en BioNodulo Cloud?');
  expect(questionText().join(' ')).toMatch(/^Este archivo se sube .* Máquina: .* créditos por hora\. .* Contiene una contraseña \(S3 Download: /);
});

it('keeps an account error of another kind as it is', async () => {
  const { accountTrouble } = await import('../features/runs/cloudRunTrouble');
  expect(accountTrouble(new WebsiteApiError('Viewers cannot run workflows', 403))).toBeNull();
  expect(accountTrouble(new Error('anything'))).toBeNull();
});
