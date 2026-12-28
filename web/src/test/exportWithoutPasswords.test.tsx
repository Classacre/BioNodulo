// No typed password leaves the app in an exported picture, a JSON file or a
// share address, and whoever opens one of them is asked for each again. The
// catalogue is the real one, and the picture is read back from its own bytes.
import { act, cleanup, fireEvent, render, renderHook, screen, waitFor } from '@testing-library/react';
import type { TFunction } from 'i18next';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import rawMetadata from '../../../bionodulo/nodes/node_metadata.json';
import { useTabActions } from '../app/useTabActions';
import type { CommandContext } from '../commands/context';
import { WORKFLOW_COMMANDS } from '../commands/definitions/workflow';
import ParamControl from '../components/canvas/ParamControl';
import { DEFAULT_EXPORT_OPTIONS, downloadExport, downloadWorkflowJson, downloadWorkflowsArchive, exportSpec } from '../features/export/exportSpecs';
import { checkGraph } from '../features/issues/graphChecks';
import { useTemplateActions, type TemplateActionsHost } from '../features/templates/useTemplateActions';
import { CLOSED_TAB_CONTENT_KEY } from '../features/workflow/closedTabs';
import type { OpenWorkflow } from '../features/workflow/openWorkflow';
import { passwordsToEnter, withoutPasswords } from '../features/workflow/withoutPasswords';
import { normalizeObjectInfo } from '../hooks/data/useObjectInfo';
import i18n, { setLanguage } from '../i18n';
import { getDialogSnapshot, resolveDialog } from '../state/dialogs';
import { dismissAllNotifications, getNotificationsSnapshot } from '../state/notifications';
import { nodeCatalogAtom } from '../state/openTab';
import type { InputSpec, Workflow, WorkflowNode } from '../types';
import { LOCAL_BROWSER_STORAGE_SCOPE } from '../utils/browserStorageScope';
import { extractWorkflowFromPng } from '../utils/pngMetadata';
import { promptWorkflowRunParameters } from '../utils/workflowParameters';
import { buildShareUrl, readWorkflowFromHash } from '../utils/workflowShare';

const ONE_PIXEL_PNG = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==';
vi.mock('../utils/workflowPicture', () => ({
  renderExportPicturePng: vi.fn(async () => ONE_PIXEL_PNG), appThumbnailTheme: vi.fn(() => ({})), drawWorkflowPicture: vi.fn(),
}));
const api = vi.hoisted(() => ({ apiPost: vi.fn() }));
vi.mock('../api/client', async importOriginal => ({ ...(await importOriginal<typeof import('../api/client')>()), apiPost: api.apiPost }));

const store = getDefaultStore();
const catalogue = normalizeObjectInfo(rawMetadata);
const node = (id: string, type: string, params: Record<string, unknown> = {}, more: object = {}) => (
  { id, type, position: [0, 0], params, ...more } as WorkflowNode
);
const wf = (nodes: WorkflowNode[], more: object = {}): Workflow => ({
  id: 'wf', version: '2.0', app: 'bionodulo', name: 'Shared', description: '', nodes, edges: [], outputs: {}, parameters: [], ...more,
}) as Workflow;

/** A password in every kind of place, each "planted-…". */
const planted = () => wf([
  node('ask', 'http_request', {
    url: 'https://ada:planted-address@h.example/v1?page=2', password: 'planted-step', username: 'ada', auth_mode: 'basic', bearer_token: 'planted-not-shown',
    headers: '{"Authorization": "Bearer planted-header", "Accept": "text/plain"}', query_params: 'page=1&api_key=planted-query',
  }, { ui: { title: 'Ask the server' } }),
  node('group', 'subgraph', {
    workflow: { nodes: [node('inner', 'llm_prompt', { api_key: 'planted-inner', prompt: 'Say hello' }), node('fed', 'llm_prompt', {})], edges: [],
      parameters: [{ name: 'inner_token', type: 'STRING', value: 'planted-inner-parameter' }] },
    input_ports: [{ name: 'in__fed__api_key', innerNodeId: 'fed', innerSlot: 'api_key' }, { name: 'access', innerNodeId: 'fed', innerSlot: 'api_key' }],
    output_ports: [], access: 'planted-port',
  }, { ui: { title: 'Two questions' } }),
  node('odd', 'a_step_nobody_has', { api_key: 'planted-unknown', settings: { deep: [{ name: 'DB_PASSWORD', value: 'planted-pair' }] }, note: 'kept' }),
  node('old', 'a_step_nobody_has', {}, { inputs: { token: { type: 'STRING', value: 'planted-input' } }, widgets: { secret: 'planted-widget' } }),
  node('later', 'workflow_trigger', { payload: '{"api_key": "planted-json", "sample": "S1"}' }),
  node('uses', 'llm_prompt', { api_key: '{{ mine }}' }),
], { parameters: [
  { name: 'api_key', type: 'STRING', value: 'planted-parameter', default: 'planted-default' },
  { name: 'mine', type: 'STRING', default: 'planted-named', description: 'Your key' },
  { name: 'sample', type: 'STRING', default: 'S1' },
] });

/** What looks like a password and is none. */
const ordinary = () => wf([
  node('get', 's3_download', { key: 'reads/a.fastq.gz', bucket: 'b' }),
  node('tell', 'notification', { secret_key: 'SMTP_PASSWORD', smtp_password: 'credential://mail' }),
  node('ask', 'http_request', {
    bearer_token: '{{token}}', password: '', url: 'https://h.example/v1?page=2',
    headers: '{"Authorization": "Token credential://service", "X-Sample": "{{sample}}"}',
  }),
  node('sub', 'sub_workflow', { inherit_secrets: true, workflow_path: '/home/ada/w.json' }),
  node('beacon', 'beacon2_runs', { db_password: 'example' }),
  node('file', 'input_file', { file: 's3://ada@bucket/key.txt' }),
], { parameters: [{ name: 'sample', type: 'STRING', default: 'S1' }, { name: 'token', type: 'STRING', required: true }] });

const saved: Array<{ blob: Blob; name: string }> = [];
let blobs = new Map<string, Blob>();
beforeEach(async () => {
  await setLanguage('en');
  store.set(nodeCatalogAtom, catalogue);
  saved.length = 0;
  blobs = new Map();
  api.apiPost.mockReset().mockResolvedValue({ content: 'converted' });
  vi.spyOn(URL, 'createObjectURL').mockImplementation(blob => {
    blobs.set(`blob:${blobs.size}`, blob as Blob);
    return `blob:${blobs.size - 1}`;
  });
  vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => undefined);
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
    saved.push({ blob: blobs.get(this.href)!, name: this.download });
  });
  dismissAllNotifications();
});
afterEach(async () => {
  cleanup();
  vi.restoreAllMocks();
  store.set(nodeCatalogAtom, {});
  await setLanguage('en');
});

const bytesOf = (blob: Blob) => new Promise<Uint8Array>(resolve => {
  const reader = new FileReader();
  reader.onload = () => resolve(new Uint8Array(reader.result as ArrayBuffer));
  reader.readAsArrayBuffer(blob);
});
const textOf = async (blob: Blob) => new TextDecoder('latin1').decode(await bytesOf(blob));

/** The three ways out, each with every byte that leaves and the workflow somebody opens from it. */
const WAYS: Record<string, (workflow: Workflow, objectInfo?: typeof catalogue) => Promise<{ raw: string; opened: Workflow }>> = {
  picture: async (workflow, objectInfo = catalogue) => {
    const spec = exportSpec('image');
    downloadExport(spec, await spec.generate(workflow, DEFAULT_EXPORT_OPTIONS, { objectInfo }), workflow, DEFAULT_EXPORT_OPTIONS, objectInfo);
    const { blob } = saved.pop()!;
    return { raw: await textOf(blob), opened: extractWorkflowFromPng(await bytesOf(blob))! };
  },
  'JSON file': async (workflow, objectInfo = catalogue) => {
    const spec = exportSpec('json');
    const content = await spec.generate(workflow, DEFAULT_EXPORT_OPTIONS, { objectInfo });
    downloadExport(spec, content, workflow, DEFAULT_EXPORT_OPTIONS, objectInfo);
    const raw = await textOf(saved.pop()!.blob);
    // What the dialog shows and copies is what the file holds.
    expect(content).toEqual({ kind: 'text', text: raw });
    return { raw, opened: JSON.parse(raw) as Workflow };
  },
  'share address': async (workflow, objectInfo = catalogue) => {
    const { url } = (await buildShareUrl(workflow, objectInfo, 'https://editor.example/'))!;
    const encoded = url.slice(url.indexOf('#wf=') + 4).replace(/-/g, '+').replace(/_/g, '/');
    return { raw: url + atob(encoded), opened: readWorkflowFromHash(url.slice(url.indexOf('#')))! };
  },
};

describe.each(Object.entries(WAYS))('the %s', (_name, leave) => {
  it('holds no typed password, wherever it was typed', async () => {
    const workflow = planted();
    const before = structuredClone(workflow);
    const { raw, opened } = await leave(workflow);

    expect(raw).not.toContain('planted');
    expect(opened.nodes[0].params).toEqual({
      url: 'https://***@h.example/v1?page=2', password: '***', username: 'ada', auth_mode: 'basic',
      headers: '{"Authorization":"***","Accept":"text/plain"}', query_params: '***',
    });
    expect(opened.nodes[2].params).toEqual({ api_key: '***', settings: { deep: [{ name: 'DB_PASSWORD', value: '***' }] }, note: 'kept' });
    expect(opened.parameters).toEqual([
      { name: 'api_key', type: 'STRING', value: '***', default: '***' },
      { name: 'mine', type: 'STRING', default: '***', description: 'Your key' },
      { name: 'sample', type: 'STRING', default: 'S1' },
    ]);
    expect(workflow).toEqual(before);
  });

  it('keeps every value that is no password, and has nothing to ask for', async () => {
    const { opened } = await leave(ordinary());
    expect(opened).toEqual({ ...ordinary(), groups: [] });
    expect(passwordsToEnter(opened, catalogue)).toEqual([]);
  });

  it('goes by the names while the catalogue is not there', async () => {
    const { raw, opened } = await leave(planted(), {});
    // Only what the catalogue knows (a port that leads to a key) can be missed, and its port here is not named like one.
    expect(raw.match(/planted-[a-z-]+/g) ?? []).toEqual([]);
    expect(opened.nodes[0].params.password).toBe('***');
  });

  it('is asked about when it is opened, and again out of the app it still holds none', async () => {
    const { opened } = await leave(planted());
    expect(passwordsToEnter(opened, catalogue)).toEqual([
      'Ask the server: URL', 'Ask the server: Password', 'Ask the server: Headers', 'Ask the server: Query params',
      'Two questions / LLM Prompt: API key', 'Two questions: inner_token', expect.stringMatching(/^Two questions: /),
      'a_step_nobody_has: API key', 'a_step_nobody_has: Settings', 'a_step_nobody_has: Token', 'a_step_nobody_has: Secret',
      'Workflow Trigger: Payload', 'Workflow parameters: api_key', 'Workflow parameters: mine',
    ]);
    const again = withoutPasswords(opened, catalogue);
    expect(again.places).toEqual([]);
    expect(again.workflow).toEqual(opened);
  });
});

const THE_TAB_KEEPS_THEM = 'Passwords and keys were left out of the file. The tab keeps them.';
const ENTER_AGAIN = 'Passwords and keys were left out of the file. Enter them again when you open it.';

/** The tab actions of the local editor, in a browser that cannot keep a closed tab. */
function tabActions(open: Workflow[]) {
  const realSet = Storage.prototype.setItem;
  vi.spyOn(Storage.prototype, 'setItem').mockImplementation(function (this: Storage, key: string, value: string) {
    if (key.startsWith(CLOSED_TAB_CONTENT_KEY)) throw new DOMException('quota', 'QuotaExceededError');
    realSet.call(this, key, value);
  });
  const closeTabs = vi.fn();
  const { result } = renderHook(() => useTabActions({
    editorMode: false, workflowsRef: { current: open as OpenWorkflow[] }, storageScope: LOCAL_BROWSER_STORAGE_SCOPE,
    saveStateOf: () => 'saved', isCloudRow: () => false, markSaved: vi.fn(), saveCloudWorkflowNow: vi.fn(), retryCloudSave: vi.fn(),
    saveAsCopy: vi.fn(), addTab: vi.fn(), newCloudWorkflow: vi.fn(), addWorkflow: vi.fn(), updateWorkflow: vi.fn(),
    reorderWorkflows: vi.fn(), closeTabs, reopenTabs: vi.fn(), t: i18n.t.bind(i18n),
  }));
  return { actions: result.current, closeTabs };
}

const savedMessages = () => getNotificationsSnapshot()
  .filter(({ title }) => typeof title === 'string' && title.startsWith(i18n.t('workflowTabs.savedCopy', { name: '' })))
  .map(({ message }) => message);

describe('what a person is told about the copy', () => {
  it('Ctrl+S says that the tab keeps the passwords', async () => {
    const { actions, closeTabs } = tabActions([planted()]);
    await act(() => actions.saveTab('wf'));

    expect(savedMessages()).toEqual([THE_TAB_KEEPS_THEM]);
    expect(closeTabs).not.toHaveBeenCalled();
  });

  it.each([
    ['one tab', () => [planted()], 'en', ENTER_AGAIN],
    ['several tabs', () => [planted(), { ...ordinary(), id: 'other' }], 'en', ENTER_AGAIN],
    ['one tab in Spanish', () => [planted()], 'es', 'Las contraseñas y claves se omitieron en el archivo. Introdúcelas de nuevo cuando lo abras.'],
    ['a tab without a password', () => [ordinary()], 'en', undefined],
  ] as const)('closing %s says what is true once it is closed', async (_name, open, language, message) => {
    await setLanguage(language);
    const tabs = open();
    const ids = tabs.map(({ id }) => id!);
    const { actions, closeTabs } = tabActions(tabs);

    const closing = actions.closeTabs(ids);
    await waitFor(() => expect(getDialogSnapshot()).toHaveLength(1));
    resolveDialog(getDialogSnapshot()[0].id, 'save');
    await act(() => closing);

    expect(savedMessages()).toEqual([message]);
    expect(closeTabs).toHaveBeenCalledExactlyOnceWith(ids);
    expect(saved).toHaveLength(1);
    expect(await textOf(saved[0].blob)).not.toContain('planted');
  });
});

describe('the same workflow by other ways', () => {
  it('Ctrl+S and closing tabs write a file without passwords, and say so only when there were any', async () => {
    expect(downloadWorkflowJson(planted())).toEqual({ filename: 'Shared.json', note: THE_TAB_KEEPS_THEM });
    expect(await textOf(saved.pop()!.blob)).not.toContain('planted');
    expect(downloadWorkflowJson(ordinary())).toEqual({ filename: 'Shared.json' });
    expect(downloadWorkflowsArchive([ordinary(), planted()]).note).toBe(ENTER_AGAIN);
    expect(await textOf(saved.pop()!.blob)).not.toContain('planted');
    expect(downloadWorkflowsArchive([ordinary()]).note).toBeUndefined();
  });

  it.each(['snakemake', 'nextflow', 'cwl', 'galaxy', 'references'] as const)('the conversion to %s gets none', async id => {
    await exportSpec(id).generate(planted(), DEFAULT_EXPORT_OPTIONS, { objectInfo: catalogue });
    expect(JSON.stringify(api.apiPost.mock.calls)).not.toContain('planted');
  });

  it('the address says whether something was left out', async () => {
    const writeText = vi.fn();
    vi.stubGlobal('navigator', { ...navigator, clipboard: { writeText } });
    const copy = WORKFLOW_COMMANDS.find(({ id }) => id === 'workflow.copyShareUrl')!;
    const press = async (workflow: Workflow) => {
      dismissAllNotifications();
      await copy.run({ services: { getActiveWorkflow: () => workflow, nodeCatalog: () => catalogue } } as unknown as CommandContext);
      return getNotificationsSnapshot().map(({ message }) => message);
    };
    expect(await press(planted())).toEqual([expect.stringMatching(/KB\. Passwords and keys were left out\.$/)]);
    expect(await press(ordinary())).toEqual([expect.stringMatching(/KB$/)]);
    const opened = writeText.mock.calls.map(([url]) => readWorkflowFromHash((url as string).slice((url as string).indexOf('#')))!);
    expect(opened[0].nodes[0].params.password).toBe('***');
    expect(opened[1].nodes).toEqual(ordinary().nodes);
    vi.unstubAllGlobals();
  });
});

describe('opening it again', () => {
  const owner = {};
  function importer() {
    const host = {
      editorMode: false, linkReady: false, objectInfo: catalogue, workflowsRef: { current: [] }, activeWorkflowRef: { current: { ...wf([]), id: 'tab' } },
      dirtyIdsRef: { current: new Set() }, activeIndex: 0, activeWorkflowId: 'tab', collabSessionActive: false,
      storageScope: LOCAL_BROWSER_STORAGE_SCOPE, storageOwner: owner, storageOwnerRef: { current: owner },
      setWorkflow: vi.fn(), addWorkflow: vi.fn(() => 'new'), setActiveIndex: vi.fn(), canvasRef: { current: null }, t: i18n.t as TFunction,
    } as unknown as TemplateActionsHost;
    return renderHook(() => useTemplateActions(host)).result;
  }
  const notices = () => getNotificationsSnapshot().map(({ title, message }) => [title, message]);

  it.each(Object.keys(WAYS))('from the %s names once which steps need their password', async way => {
    const { opened } = await WAYS[way](wf([
      node('ask', 'http_request', { password: 'planted-step', auth_mode: 'basic' }, { ui: { title: 'Ask the server' } }), node('llm', 'llm_prompt', { api_key: 'planted-key' }),
    ]));
    const actions = importer();
    act(() => { actions.current.importWorkflow(opened); });
    await waitFor(() => expect(notices()).toEqual([[
      '2 passwords and keys have to be entered again',
      'They were left out when the workflow was exported or shared: Ask the server: Password, LLM Prompt: API key. It runs once they are filled in.',
    ]]));
  });

  it('a file of an older version, with its values in it, gives no notice, nor does one that quotes asterisks', async () => {
    const actions = importer();
    act(() => { actions.current.importWorkflow(planted()); });
    act(() => { actions.current.importWorkflow(wf([node('say', 'llm_prompt', { prompt: 'Write *** between the parts', api_key: '' })])); });
    await act(async () => { await import('../features/templates/openedNotices'); });
    expect(notices()).toEqual([]);
  });

  it('stops a run until the password is typed: Issues lists the field, also an optional one and one in a subgraph', () => {
    const { workflow } = withoutPasswords(planted(), catalogue);
    const asked = () => checkGraph(workflow, catalogue).filter(issue => issue.message.key === 'issues.enterAgain')
      .map(({ severity, title, input, path }) => [severity, title, input, path]);
    expect(asked()).toEqual([
      ['blocker', 'Ask the server', 'password', undefined], ['blocker', 'LLM Prompt', 'api_key', ['group']],
    ]);
    workflow.nodes[0].params.password = 'typed again';
    expect(asked()).toHaveLength(1);
  });

  it('shows the field empty and asking, not as dots, and takes what is typed', () => {
    const spec: InputSpec = { type: 'STRING', default: '', password: true };
    const onCommit = vi.fn();
    render(<ParamControl pKey="api_key" spec={spec} value="***" optional onCommit={onCommit} variant="node" />);
    const field = screen.getByLabelText('API key');
    expect(field).toHaveValue('');
    expect(field).toHaveAttribute('placeholder', 'Required');
    expect(field).toHaveAttribute('aria-invalid', 'true');
    // Looking at it changes nothing: the step still asks.
    fireEvent.focus(field);
    fireEvent.blur(field);
    expect(onCommit).not.toHaveBeenCalled();
    fireEvent.change(field, { target: { value: 'typed again' } });
    expect(field).not.toHaveAttribute('aria-invalid');
    fireEvent.blur(field);
    expect(onCommit).toHaveBeenCalledExactlyOnceWith('typed again');
  });

  it('asks for a workflow parameter with an empty field, and takes no empty answer', async () => {
    const { workflow } = withoutPasswords(planted(), catalogue);
    const parameter = workflow.parameters!.filter(({ name }) => name === 'api_key');
    const prompt = vi.fn(async (options: { defaultValue?: string }): Promise<string> => options.defaultValue ?? '');
    await expect(promptWorkflowRunParameters(parameter, prompt)).rejects.toThrow("Parameter 'api_key' is required");
    expect(prompt.mock.calls[0][0].defaultValue).toBe('');
    prompt.mockResolvedValueOnce('***');
    await expect(promptWorkflowRunParameters(parameter, prompt)).rejects.toThrow("Parameter 'api_key' is required");
    prompt.mockResolvedValueOnce('typed again');
    await expect(promptWorkflowRunParameters(parameter, prompt)).resolves.toEqual({ api_key: 'typed again' });
  });
});
