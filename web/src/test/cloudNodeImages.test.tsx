// The pictures of a run stand on the steps by themselves: those of a cloud run,
// read over the website's checked preview for people who may see them, and those
// of a run on this computer, where a picture comes before a table and all of
// several can be seen.
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { RunOutput } from '@bionodulo/contract';
import { getCloudOutputPreview } from '../api/website';
import { cloudInviteSessionAtom, type CloudInviteSession } from '../auth/inviteSession';
import NodePreview from '../components/canvas/NodePreview';
import { canvasLowDetailAtom } from '../components/canvas/ZoomLod';
import '../components/canvas/previewStart';
import { workflowLinksHashes, workflowParamsHashes } from '../features/runFeedback/runResults';
import { handleRunEvent } from '../features/runs/bindRunEvents';
import { submitWorkflowRun, type RunSubmissionHost } from '../features/runs/runSubmission';
import { picturesByNode, takeExecutedWorkflow } from '../features/runs/previewRecords';
import { learnOlderInputs } from '../features/workflow/olderInputs';
import { setLanguage } from '../i18n';
import { installMcpRuntime, type McpCloudRuntime } from '../mcp/runtime';
import { cloudConfigAtom, type CloudConfig } from '../state/appAtoms';
import { cloudNodeOutputsAtom, cloudPreviewSelectionAtom } from '../state/cloudPreview';
import { lightboxImagesAtom, lightboxIndexAtom } from '../state/lightboxAtoms';
import { canvasRunScopeAtom, forgetPreviews, getRuns, setRuns } from '../state/runs';
import type { RunRecord, Workflow } from '../types';
import { deriveCloudNodeOutputs } from '../utils/cloudPreview';

vi.mock('../api/website', async importOriginal => ({
  ...(await importOriginal<typeof import('../api/website')>()), getCloudOutputPreview: vi.fn(),
}));

const store = getDefaultStore();
const read = vi.mocked(getCloudOutputPreview);
const workflow = {
  id: 'wf', name: 'W', nodes: ['a', 'b', 'c', 'd'].map(id => ({ id, type: 'plot', position: [0, 0], params: { colour: 'red' } })),
  edges: [{ id: 'e', from: { node: 'a', output: 'table' }, to: { node: 'b', input: 'table' } }],
} as unknown as Workflow;
const SIGNED = 'https://files.example/x?X-Amz-Signature=secret';
const output = (node: string, name: string, size = 4, run = 'run'): RunOutput => (
  { key: `team/${run}/${node}/${name}`, name, size, sha256: 'a'.repeat(64), contentType: 'image/png', url: SIGNED });
const made = { node_params_hash: workflowParamsHashes(workflow), node_links_hash: workflowLinksHashes(workflow) };
const cloudRun = (outputs: RunOutput[], patch: Partial<RunRecord> = {}): RunRecord => ({
  run_id: 'run', workflow_id: 'wf', workflow_name: 'W', status: 'completed', execution_plan: ['a', 'b', 'c', 'd'], node_statuses: [],
  node_outputs: {}, previews: {}, artifacts: {}, options: { cloud: true }, cloud_outputs: outputs, ...made, ...patch,
});
const config = (user: string, team = 'team') => ({ editorMode: true, user: { id: user }, team: { id: team } }) as CloudConfig;

function show(run: RunRecord, open = workflow) {
  setRuns([run]);
  store.set(canvasRunScopeAtom, { workflow: open, editorMode: true, cloudSources: new Map() });
  store.set(cloudNodeOutputsAtom, deriveCloudNodeOutputs([run], open, 'team'));
}
const draw = (...nodes: string[]) => render(<>{nodes.map(id => <section key={id} aria-label={id}><NodePreview nodeId={id} /></section>)}</>);
const step = (id: string) => screen.getByLabelText(id);
const picture = (id: string) => step(id).querySelector('img');
const marks = (id: string) => step(id).querySelector('.bio-node-preview-stale')?.textContent ?? null;
const asked = () => read.mock.calls.map(([, key]) => key.split('/').slice(2).join('/'));
const png = (size = 4) => new Blob(['x'.repeat(size)], { type: 'image/png' });

/** Which elements are in sight, as the browser would tell. */
class Sight {
  static all = new Set<Sight>();
  private seen: Element | null = null;
  constructor(private readonly tell: (entries: { isIntersecting: boolean }[]) => void) { Sight.all.add(this); }
  observe(element: Element) { this.seen = element; }
  disconnect() { Sight.all.delete(this); }
  static set(id: string, isIntersecting: boolean) {
    act(() => { for (const one of Sight.all) if (one.seen?.closest(`[aria-label="${id}"]`)) one.tell([{ isIntersecting }]); });
  }
}

let addresses = 0;
beforeEach(async () => {
  await setLanguage('en');
  read.mockReset();
  read.mockImplementation(async () => png());
  URL.createObjectURL = vi.fn(() => `blob:picture-${addresses += 1}`);
  URL.revokeObjectURL = vi.fn();
  store.set(cloudConfigAtom, config('user'));
});
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  installMcpRuntime(undefined);
  act(() => {
    setRuns([]);
    store.set(cloudNodeOutputsAtom, {});
    store.set(cloudInviteSessionAtom, null);
    store.set(cloudConfigAtom, null);
    store.set(cloudPreviewSelectionAtom, null);
    store.set(canvasLowDetailAtom, false);
    store.set(canvasRunScopeAtom, { workflow: null, editorMode: false, cloudSources: new Map() });
  });
});

describe('a picture of a cloud run', () => {
  it('stands on its step without a click, and no signed address is in the page', async () => {
    show(cloudRun([output('a', 'table.tsv'), output('a', 'plot.png')]));
    draw('a', 'b');
    await waitFor(() => expect(picture('a')).toHaveAttribute('src', expect.stringMatching(/^blob:/)));
    expect(picture('a')).toHaveAttribute('alt', 'plot.png');
    expect(read).toHaveBeenCalledExactlyOnceWith('run', 'team/run/a/plot.png', expect.any(AbortSignal), 'team');
    expect(document.documentElement.innerHTML).not.toContain('X-Amz-Signature');
    expect(step('b')).toBeEmptyDOMElement();
    // Opens where the file can be saved as well.
    fireEvent.click(screen.getByRole('button', { name: 'Open plot.png' }));
    expect(store.get(cloudPreviewSelectionAtom)).toMatchObject({ runId: 'run', output: { key: 'team/run/a/plot.png' } });
    expect(store.get(cloudPreviewSelectionAtom)!.output).not.toHaveProperty('url');
    fireEvent.click(screen.getByRole('button', { name: /plot\.png/, expanded: true }));
    expect(picture('a')).toBeNull();
  });

  it('has its room before it is there', async () => {
    let send: (blob: Blob) => void = () => {};
    read.mockImplementation(() => new Promise(resolve => { send = resolve; }));
    show(cloudRun([output('a', 'plot.png')]));
    draw('a');
    const room = step('a').querySelector('.bio-node-preview-picture')!;
    expect(room).toHaveTextContent('Loading...');
    await act(async () => send(png()));
    expect(room.querySelector('img')).not.toBeNull();
    expect(step('a').querySelector('.bio-node-preview-picture')).toBe(room);
  });

  it('goes through all pictures of the step, one read at a time', async () => {
    show(cloudRun([output('a', 'one.png'), output('a', 'two.svg'), output('a', 'three.webp')]));
    draw('a');
    await waitFor(() => expect(picture('a')).toHaveAttribute('alt', 'one.png'));
    expect(step('a')).toHaveTextContent('1 of 3');
    expect(asked()).toEqual(['a/one.png']);
    fireEvent.click(screen.getByRole('button', { name: 'Next result' }));
    await waitFor(() => expect(picture('a')).toHaveAttribute('alt', 'two.svg'));
    fireEvent.click(screen.getByRole('button', { name: 'Previous result' }));
    fireEvent.click(screen.getByRole('button', { name: 'Previous result' }));
    await waitFor(() => expect(picture('a')).toHaveAttribute('alt', 'three.webp'));
    expect(step('a')).toHaveTextContent('3 of 3');
    // What was read is kept.
    fireEvent.click(screen.getByRole('button', { name: 'Next result' }));
    expect(picture('a')).toHaveAttribute('alt', 'one.png');
    expect(asked()).toHaveLength(3);
  });

  it('says when it is too large, and opens it instead of reading it', () => {
    show(cloudRun([output('a', 'plot.png', 3 * 1024 * 1024)]));
    draw('a');
    expect(step('a')).toHaveTextContent('Too large to show here (3.0 MB).');
    expect(read).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Open' }));
    expect(store.get(cloudPreviewSelectionAtom)?.output.name).toBe('plot.png');
  });

  it.each([
    ['the website refuses it', () => Promise.reject(new Error('Output not found')), 'Output not found'],
    ['it has another size than the run noted', async () => png(9), 'The preview does not match the verified output size.'],
  ])('says so when %s, and can be asked for again', async (_, answer, reason) => {
    read.mockImplementationOnce(answer);
    show(cloudRun([output('a', 'plot.png')]));
    draw('a');
    expect(await screen.findByText('Could not load this picture.')).toHaveAttribute('title', reason);
    expect(step('a')).not.toHaveTextContent('Loading');
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }));
    await waitFor(() => expect(picture('a')).not.toBeNull());
  });

  it('does not say "Loading" for ever', async () => {
    vi.useFakeTimers();
    read.mockImplementation(() => new Promise(() => {}));
    show(cloudRun([output('a', 'plot.png')]));
    draw('a');
    expect(step('a')).toHaveTextContent('Loading...');
    await act(() => vi.advanceTimersByTimeAsync(61_000));
    expect(step('a')).toHaveTextContent('Could not load this picture.');
    expect(read.mock.calls[0][2].aborted).toBe(true);
  });

  it('says so when the bytes are no picture', async () => {
    show(cloudRun([output('a', 'plot.png')]));
    draw('a');
    await waitFor(() => expect(picture('a')).not.toBeNull());
    fireEvent.error(picture('a')!);
    expect(step('a')).toHaveTextContent('Could not load this picture.');
  });
});

describe('which pictures are read, and how long they are kept', () => {
  it('only those in sight, two at a time, and not when the steps are too small to see one', async () => {
    vi.stubGlobal('IntersectionObserver', Sight);
    const sends: ((blob: Blob) => void)[] = [];
    read.mockImplementation(() => new Promise(resolve => { sends.push(resolve); }));
    store.set(canvasLowDetailAtom, true);
    show(cloudRun(['a', 'b', 'c', 'd'].map(node => output(node, 'plot.png'))));
    draw('a', 'b', 'c', 'd');
    Sight.set('a', true);
    expect(read).not.toHaveBeenCalled();
    act(() => store.set(canvasLowDetailAtom, false));
    expect(asked()).toEqual(['a/plot.png']);
    Sight.set('b', true);
    Sight.set('c', true);
    Sight.set('d', true);
    expect(asked()).toEqual(['a/plot.png', 'b/plot.png']);
    // It left the screen before its turn came.
    Sight.set('c', false);
    await act(async () => sends[0](png()));
    expect(asked()).toEqual(['a/plot.png', 'b/plot.png', 'd/plot.png']);
    // Out of sight and back: it is still there.
    Sight.set('a', false);
    Sight.set('a', true);
    expect(picture('a')).not.toBeNull();
    expect(read).toHaveBeenCalledTimes(3);
  });

  it('gives the address back when the step shows another run', async () => {
    show(cloudRun([output('a', 'plot.png')]));
    draw('a');
    await waitFor(() => expect(picture('a')).not.toBeNull());
    const first = picture('a')!.getAttribute('src');
    act(() => show(cloudRun([output('a', 'plot.png', 4, 'next')], { run_id: 'next' })));
    expect(URL.revokeObjectURL).toHaveBeenCalledExactlyOnceWith(first);
    await waitFor(() => expect(picture('a')).not.toBeNull());
    expect(picture('a')!.getAttribute('src')).not.toBe(first);
  });

  it('shows nobody else what this person read', async () => {
    show(cloudRun([output('a', 'plot.png'), output('b', 'plot.png')]));
    draw('a');
    await waitFor(() => expect(picture('a')).not.toBeNull());
    const first = picture('a')!.getAttribute('src');
    // A guest on a share link has no right to the results of the team.
    act(() => store.set(cloudInviteSessionAtom, { member: false } as CloudInviteSession));
    expect(step('a')).toBeEmptyDOMElement();
    expect(URL.revokeObjectURL).toHaveBeenCalledWith(first);
    read.mockImplementation(() => new Promise(() => {}));
    act(() => { store.set(cloudInviteSessionAtom, null); });
    expect(picture('a')).toBeNull();
    const signal = read.mock.lastCall![2];
    act(() => store.set(cloudConfigAtom, config('another')));
    expect(signal.aborted).toBe(true);
    expect(URL.createObjectURL).toHaveBeenCalledTimes(1);
  });

  it('come as text in a chat, which cannot carry the bytes', async () => {
    const request = vi.fn(async () => Response.json({ success: true, data: { kind: 'image', type: 'image/png', base64: 'eA==', size: 4 } }));
    installMcpRuntime({ request } as unknown as McpCloudRuntime);
    show(cloudRun([output('a', 'plot.png')]));
    draw('a');
    await waitFor(() => expect(picture('a')).toHaveAttribute('src', 'data:image/png;base64,eA=='));
    expect(request).toHaveBeenCalledExactlyOnceWith(
      'website', `/runs/run/outputs/start?key=${encodeURIComponent('team/run/a/plot.png')}&bytes=1048576`, expect.anything());
    expect(read).not.toHaveBeenCalled();
  });
});

describe('the age of a picture of a cloud run', () => {
  const edited = { ...workflow, nodes: workflow.nodes.map(node => (node.id === 'a' ? { ...node, params: { colour: 'blue' } } : node)) };
  const outputs = ['a', 'b', 'c'].map(node => output(node, 'plot.png'));

  it('is told on the changed step and those behind it, and nowhere else', () => {
    show(cloudRun(outputs));
    draw('a', 'b', 'c');
    expect(['a', 'b', 'c'].map(marks)).toEqual([null, null, null]);
    act(() => store.set(canvasRunScopeAtom, { workflow: edited, editorMode: true, cloudSources: new Map() }));
    expect(['a', 'b', 'c'].map(marks)).toEqual(['outdated', 'outdated', null]);
  });

  it('is known of a run started here, which carries what it was made with', async () => {
    const host = {
      editorMode: true, objectInfo: {}, validate: async () => ({ valid: true, errors: [], warnings: [] }), resolve: async () => null,
      submit: async () => ({ run_id: 'sent', cloud: true }), cloudRuns: { poll: vi.fn(), rememberSource: vi.fn(), reconcileSubmission: vi.fn() },
    } as unknown as RunSubmissionHost;
    // Steps that only draw: nothing asks for their inputs.
    const notes = { ...workflow, nodes: [{ id: 'n', type: 'note', position: [0, 0], params: { text: 'x' } }], edges: [] } as unknown as Workflow;
    await submitWorkflowRun({ workflow: notes, mode: 'cloud' }, host);
    expect(getRuns().find(run => run.run_id === 'sent')).toMatchObject({
      node_params_hash: workflowParamsHashes(notes), node_links_hash: workflowLinksHashes(notes),
    });
  });

  it('is compared after a reload with the workflow among the results, where a difference proves nothing', async () => {
    learnOlderInputs({}, () => {});
    show(cloudRun(outputs, { node_params_hash: undefined, node_links_hash: undefined }));
    draw('a', 'b', 'c');
    expect(['a', 'b', 'c'].map(marks)).toEqual(['not checked', 'not checked', 'not checked']);
    // The machine put its own path in the place of the uploaded file.
    await act(() => takeExecutedWorkflow('run', edited));
    expect(['a', 'b', 'c'].map(marks)).toEqual(['not checked', 'not checked', null]);
  });
});

describe('the pictures of a run on this computer', () => {
  const local = (patch: Partial<RunRecord>): RunRecord => ({
    run_id: 'here', workflow_id: 'wf', workflow_name: 'W', status: 'completed', execution_plan: ['a'], node_statuses: [],
    node_outputs: {}, previews: {}, artifacts: {}, ...made, ...patch,
  });
  const open = (run: RunRecord) => {
    setRuns([run]);
    store.set(canvasRunScopeAtom, { workflow, editorMode: false, cloudSources: new Map() });
  };
  const entry = (path: string, scoped_id?: string) => ({ node_id: 'a', path, ...(scoped_id && { scoped_id }) });
  const event = (path: string, scoped_id = 'a') => handleRunEvent(
    { type: 'preview', data: { run_id: 'here', node_id: 'a', path, scoped_id } }, { t: ((key: string) => key) as never, quiet: true });

  it('come before the table the step made too, and all of them can be seen', () => {
    const pictures = picturesByNode([entry('/r/a/ma.png'), entry('/r/a/counts.tsv'), entry('/r/a/pca.svg'), entry('/r/a/ma.png')]);
    expect(pictures).toEqual({ a: ['/r/a/ma.png', '/r/a/pca.svg'] });
    open(local({ previews: { a: '/r/a/counts.tsv' }, pictures }));
    draw('a');
    expect(picture('a')).toHaveAttribute('alt', 'ma.png');
    expect(step('a')).toHaveTextContent('1 of 3');
    fireEvent.click(screen.getByRole('button', { name: 'Next result' }));
    expect(picture('a')).toHaveAttribute('src', '/api/previews/here/a?path=%2Fr%2Fa%2Fpca.svg');
    fireEvent.click(picture('a')!);
    expect(store.get(lightboxImagesAtom).map(image => image.filename)).toEqual(['ma.png', 'pca.svg']);
    expect(store.get(lightboxIndexAtom)).toBe(1);
  });

  it('is the one picture beside a table, although the engine names the table', () => {
    open(local({ previews: { a: '/r/a/counts.tsv' }, pictures: { a: ['/r/a/ma.png'] } }));
    draw('a');
    expect(picture('a')).toHaveAttribute('alt', 'ma.png');
    expect(step('a')).toHaveTextContent('1 of 2');
  });

  it('gather while the step runs, and are those of its latest pass in a loop', () => {
    open(local({ status: 'running' }));
    event('/r/a/1/one.png', 'loop@0001/a');
    event('/r/a/1/two.png', 'loop@0001/a');
    expect(getRuns()[0].pictures).toEqual({ a: ['/r/a/1/one.png', '/r/a/1/two.png'] });
    event('/r/a/2/one.png', 'loop@0002/a');
    expect(getRuns()[0].pictures).toEqual({ a: ['/r/a/2/one.png'] });
    // Tried again: the engine deleted them.
    forgetPreviews('here', 'loop@0002/a');
    expect(getRuns()[0].pictures).toEqual({});
    // The record lists every pass; passes that ran side by side stand mixed.
    expect(picturesByNode([
      entry('/r/a/1/one.png', 'loop@0001/a'), entry('/r/a/2/one.png', 'loop@0002/a'),
      entry('/r/a/1/two.png', 'loop@0001/a'), entry('/r/a/2/two.png', 'loop@0002/a'),
    ])).toEqual({ a: ['/r/a/2/one.png', '/r/a/2/two.png'] });
  });

  it('say so when a file is no longer there', () => {
    open(local({ previews: { a: '/r/a/ma.png' } }));
    draw('a');
    vi.useFakeTimers();
    for (let time = 0; time < 2; time += 1) {
      fireEvent.error(picture('a')!);
      act(() => { vi.advanceTimersByTime(1000); });
    }
    vi.useRealTimers();
    fireEvent.error(picture('a')!);
    expect(step('a')).toHaveTextContent('Could not load this picture.');
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }));
    expect(picture('a')).not.toBeNull();
  });
});
