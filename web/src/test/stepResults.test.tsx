// What a run leaves stands on its step: one result at a time in a fixed order,
// or the one a person opened there, which the next run shows first too. The same
// after a run on this computer, a run in the cloud and inside a chat.
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { ReactFlowProvider } from '@xyflow/react';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { RunOutput } from '@bionodulo/contract';
import { WebsiteApiError, call, getCloudOutputPreview } from '../api/website';
import '../components/canvas/previewStart';
import NodeResults, { NodeResultMenu } from '../components/canvas/NodeResults';
import CloudOutputPreviewModal from '../components/modals/CloudOutputPreviewModal';
import type { CloudStart } from '../features/cloudRuns/readCloudStart';
import { RESULT_CHOICE_KEY, RESULT_CHOICE_LIMIT } from '../features/runFeedback/resultChoice';
import { resultKind } from '../features/runFeedback/resultKind';
import { nodeLogsTargetAtom } from '../features/runFeedback/runResults';
import { workflowDocuments } from '../features/workflow/documents';
import { setLanguage } from '../i18n';
import { installMcpRuntime, type McpCloudRuntime } from '../mcp/runtime';
import { authUserAtom, cloudConfigAtom, type CloudConfig } from '../state/appAtoms';
import { cloudNodeOutputsAtom, cloudPreviewSelectionAtom } from '../state/cloudPreview';
import { htmlPreviewStateAtom, lightboxImagesAtom, lightboxIndexAtom, lightboxOpenAtom } from '../state/lightboxAtoms';
import { browserStorageScopeAtom } from '../state/ownership';
import { canvasRunScopeAtom, getRuns, setRuns } from '../state/runs';
import type { NodeOutputValue, RunRecord, Workflow } from '../types';
import { resolveBrowserStorageScope } from '../utils/browserStorageScope';
import { deriveCloudNodeOutputs } from '../utils/cloudPreview';
import { tableHead } from '../utils/fileHead';

vi.mock('../api/website', async importOriginal => ({
  ...(await importOriginal<typeof import('../api/website')>()), getCloudOutputPreview: vi.fn(), call: vi.fn(),
}));

const store = getDefaultStore();
const workflowOf = (id: string): Workflow => ({
  id, name: 'W', edges: [], nodes: ['a', 'b', 'c', 'd'].map(node => ({ id: node, type: 'plot', position: [0, 0], params: {} })),
} as unknown as Workflow);
const base = { workflow_name: 'W', status: 'completed', node_statuses: [], node_outputs: {}, previews: {}, artifacts: {} } as const;

/** A run on this computer in which step `a` gave these files, by output. */
function runHere(id: string, files: Record<string, NodeOutputValue>, patch: Partial<RunRecord> = {}, workflowId = 'wf') {
  const outputs = Object.fromEntries(Object.entries(files).map(([output, file]) => (
    [output, typeof file === 'string' ? `/runs/${id}/a/${file}` : file])));
  act(() => {
    store.set(canvasRunScopeAtom, { workflow: workflowOf(workflowId), editorMode: false, cloudSources: new Map() });
    setRuns(runs => [{
      ...base, run_id: id, workflow_id: workflowId, execution_plan: ['a'], node_statuses: [{ node_id: 'a', status: 'completed' as const }],
      node_outputs: { a: outputs }, ...patch,
    } as RunRecord, ...runs]);
  });
}

const output = (run: string, node: string, name: string, size = 40): RunOutput => (
  { key: `team/${run}/${node}/${name}`, name: name.split('/').pop()!, size, sha256: 'a'.repeat(64), contentType: '', url: 'https://files.example/signed' });

/** A run in the cloud, whose results the website lists in this order. */
function runInCloud(id: string, files: Record<string, string[]>, workflowId = 'wf', editorMode = true) {
  const run = {
    ...base, run_id: id, workflow_id: workflowId, execution_plan: Object.keys(files), options: { cloud: true },
    cloud_outputs: Object.entries(files).flatMap(([node, names]) => names.map(name => output(id, node, name))),
  } as unknown as RunRecord;
  act(() => {
    store.set(canvasRunScopeAtom, { workflow: workflowOf(workflowId), editorMode, cloudSources: new Map() });
    setRuns([run]);
    store.set(cloudNodeOutputsAtom, deriveCloudNodeOutputs([run], workflowOf(workflowId), editorMode ? 'team' : undefined));
  });
}

const draw = (...nodes: string[]) => render(
  <ReactFlowProvider>
    {(nodes.length ? nodes : ['a']).map(id => (
      <section key={id} aria-label={id}>
        <NodeResultMenu nodeId={id} title={`Step ${id}`} />
        <NodeResults viewId={id} nodeId={id} />
      </section>
    ))}
  </ReactFlowProvider>,
);
const step = (id = 'a') => screen.getByLabelText(id);
/** The name in the bar of the frame: what stands on the step. */
const stands = (id = 'a') => step(id).querySelector('.bio-node-preview-name')?.textContent ?? null;
const named = (id = 'a') => [...step(id).querySelectorAll('.node-run-output-chip')].map(chip => chip.textContent);
const next = () => fireEvent.click(screen.getByRole('button', { name: 'Next result' }));
function openFromEye(name: string, id = 'a') {
  fireEvent.click(within(step(id)).getByRole('button', { name: `Results of Step ${id}` }));
  fireEvent.click(within(screen.getByRole('menu')).getByText(name));
}

const TABLE = 'gene\tcount\n' + Array.from({ length: 8 }, (_, row) => `G${row}\t${row}\n`).join('');
const FILES: Record<string, string> = { 'genes.tsv': TABLE, 'notes.txt': 'line one\nline two\n' };
const contentOf = (path: string) => FILES[path.split('/').pop()!] ?? TABLE;
const fetchMock = vi.fn<(url: string, init?: RequestInit) => Promise<Response>>();
const start = vi.mocked(call);
const starts = () => start.mock.calls.map(([path]) => new URL(path, 'https://x').searchParams).map(query => [query.get('key'), query.get('bytes')]);
const asText = (text: string, cut = false): CloudStart => ({ kind: 'text', text, cut, size: text.length });

/** Which steps are in sight, as the browser would tell. */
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

const personOf = (user: string, team = 'team') => ({ editorMode: true, user: { id: user }, team: { id: team } }) as CloudConfig;
function signIn(config: CloudConfig) {
  act(() => {
    store.set(cloudConfigAtom, config);
    store.set(browserStorageScopeAtom, resolveBrowserStorageScope(config));
  });
}

beforeEach(async () => {
  await setLanguage('en');
  localStorage.clear();
  fetchMock.mockReset();
  fetchMock.mockImplementation(async url => new Response(contentOf(decodeURIComponent(url))));
  vi.stubGlobal('fetch', fetchMock);
  start.mockReset();
  start.mockImplementation(async path => asText(contentOf(new URL(path, 'https://x').searchParams.get('key')!)));
  vi.mocked(getCloudOutputPreview).mockReset();
  vi.mocked(getCloudOutputPreview).mockImplementation(async () => new Blob(['x'.repeat(40)], { type: 'image/png' }));
  URL.createObjectURL = vi.fn(() => 'blob:picture');
  URL.revokeObjectURL = vi.fn();
  signIn({ editorMode: false } as CloudConfig);
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  installMcpRuntime(undefined);
  act(() => {
    setRuns([]);
    store.set(cloudNodeOutputsAtom, {});
    store.set(cloudConfigAtom, null);
    store.set(authUserAtom, null);
    store.set(cloudPreviewSelectionAtom, null);
    store.set(htmlPreviewStateAtom, null);
    store.set(lightboxOpenAtom, false);
    store.set(canvasRunScopeAtom, { workflow: null, editorMode: false, cloudSources: new Map() });
  });
});

describe('the kinds', () => {
  it.each([
    ['plot.SVG', 'image'], ['genes.csv', 'table'], ['calls.vcf', 'table'], ['genes.gtf', 'table'], ['peaks.bed', 'table'], ['x.tab', 'table'],
    ['stats.json', 'text'], ['notes.md', 'text'], ['seq.fasta', 'text'], ['tool.log', 'text'], ['tree.nwk', 'text'],
    ['report.html', 'page'], ['my_table.html', 'page'], ['/r/view/table.html', 'table'], ['/r/view/text.html', 'text'],
    ['reads.bam', 'none'], ['calls.vcf.gz', 'none'], ['all.zip', 'none'], ['paper.pdf', 'none'], ['D:\\r\\a\\folder', 'none'],
  ])('%s is a %s', (name, kind) => expect(resultKind(name)).toBe(kind));
});

describe.each(['this computer', 'the cloud', 'a chat'])('after a run on %s', place => {
  const inCloud = place !== 'this computer';
  const run = (id: string, ...files: string[]) => (inCloud
    ? runInCloud(id, { a: files }) : runHere(id, Object.fromEntries(files.map((file, index) => [`out_${index}`, file]))));
  beforeEach(() => {
    if (!inCloud) return;
    signIn(personOf('user'));
    if (place === 'a chat') installMcpRuntime({} as McpCloudRuntime);
  });

  it('a picture stands on the step, then a table, then lines; a page and a BAM are only named', async () => {
    if (place === 'a chat') start.mockImplementation(async path => {
      const key = new URL(path, 'https://x').searchParams.get('key')!;
      return key.endsWith('.png') ? { kind: 'image', type: 'image/png', base64: 'eA==', size: 40 } : asText(contentOf(key));
    });
    run('one', 'reads.bam', 'report.html', 'notes.txt', 'genes.tsv', 'ma.png');
    draw();
    expect(stands()).toBe('ma.png');
    expect(step()).toHaveTextContent('1 of 3');
    await waitFor(() => expect(step().querySelector('img')).not.toBeNull());
    next();
    expect(stands()).toBe('genes.tsv');
    expect(await screen.findByText('G4')).toBeInTheDocument();
    expect(screen.queryByText('G5')).toBeNull();
    expect(step()).toHaveTextContent('+3 more rows');
    next();
    // Lines are folded, and the arrows stay.
    expect(stands()).toBe('notes.txt');
    expect(screen.queryByText(/line one/)).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: /notes\.txt/, expanded: false }));
    expect(await screen.findByText(/line one/)).toBeInTheDocument();
    next();
    expect(stands()).toBe('ma.png');
    expect(document.querySelector('iframe')).toBeNull();
    // The eye lists them in the same order, those nobody can show last.
    fireEvent.click(screen.getByRole('button', { name: 'Results of Step a' }));
    expect(screen.getAllByRole('menuitem').map(row => row.textContent!.replace(/\d+ B$/, ''))).toEqual(
      ['ma.png', 'genes.tsv', 'notes.txt', 'report.html', 'reads.bam']);
  });

  it('a table that was opened there comes first, also after the next run', async () => {
    run('one', 'ma.png', 'genes.tsv');
    draw();
    next();
    fireEvent.click(await screen.findByText('G1'));
    if (inCloud) expect(store.get(cloudPreviewSelectionAtom)).toMatchObject({ runId: 'one', output: { name: 'genes.tsv' } });
    else expect(store.get(htmlPreviewStateAtom)).toMatchObject({ filename: 'genes.tsv', path: '/runs/one/a/genes.tsv' });
    expect(stands()).toBe('genes.tsv');
    run('two', 'ma.png', 'genes.tsv');
    expect(stands()).toBe('genes.tsv');
    expect(await screen.findByText('G1')).toBeInTheDocument();
    // A step that is drawn anew, as after a reload, knows it too.
    cleanup();
    draw();
    expect(stands()).toBe('genes.tsv');
    openFromEye('ma.png');
    expect(stands()).toBe('ma.png');
  });

  it('going on with the arrows chooses nothing, and neither does opening a page or a BAM', () => {
    run('one', 'ma.png', 'genes.tsv', 'report.html', 'reads.bam');
    draw();
    next();
    expect(stands()).toBe('genes.tsv');
    openFromEye('report.html');
    openFromEye('reads.bam');
    expect(stands()).toBe('genes.tsv');
    expect(Object.keys(localStorage).filter(key => key.startsWith(RESULT_CHOICE_KEY))).toEqual([]);
    run('two', 'ma.png', 'genes.tsv', 'report.html', 'reads.bam');
    expect(stands()).toBe('ma.png');
  });

  it('names a single result once, in the frame', () => {
    run('one', 'genes.tsv');
    draw();
    expect(stands()).toBe('genes.tsv');
    expect(named()).toEqual([]);
    run('two', 'reads.bam');
    expect(stands()).toBeNull();
    expect(named()).toEqual(['reads.bam']);
  });
});

describe('which result the next run shows first', () => {
  const choose = (files: Record<string, string>, name: string) => {
    runHere('one', files);
    draw();
    openFromEye(name);
    expect(stands()).toBe(name);
  };

  it('is the one of the same name', () => {
    choose({ plot: 'ma.png', counts: 'counts.tsv', genes: 'genes.tsv' }, 'genes.tsv');
    runHere('two', { plot: 'ma.png', genes: 'other.tsv', counts: 'genes.tsv' });
    expect(stands()).toBe('genes.tsv');
  });

  it('is of several of that name the one in the same folder', () => {
    runHere('one', { one: 'first/plot.png', two: 'second/plot.png' });
    draw();
    openFromEye('second/plot.png');
    runHere('two', { one: 'first/plot.png', two: 'second/plot.png' });
    expect(step().querySelector('img')).toHaveAttribute('src', expect.stringContaining(encodeURIComponent('second/plot.png')));
  });

  it('is else what the same output gave', () => {
    choose({ plot: 'ma.png', counts: 'counts_monday.tsv', genes: 'genes_monday.tsv' }, 'genes_monday.tsv');
    runHere('two', { plot: 'ma.png', counts: 'counts_friday.tsv', genes: 'genes_friday.tsv' });
    expect(stands()).toBe('genes_friday.tsv');
  });

  it('is else the first of the same kind', () => {
    choose({ plot: 'ma.png', genes: 'genes.tsv' }, 'genes.tsv');
    runHere('two', { plot: 'ma.png', notes: 'notes.txt', x: 'x.csv', y: 'y.csv' });
    expect(stands()).toBe('x.csv');
  });

  it('is else the picture', () => {
    choose({ plot: 'ma.png', genes: 'genes.tsv' }, 'genes.tsv');
    runHere('two', { notes: 'notes.txt', plot: 'ma.png' });
    expect(stands()).toBe('ma.png');
  });

  it('can be chosen by the name of the file on the step, and lines that were chosen are open', async () => {
    runHere('one', { plot: 'ma.png', notes: 'notes.txt' });
    draw();
    fireEvent.click(within(step()).getByRole('button', { name: 'notes.txt', description: /open/i }));
    expect(store.get(htmlPreviewStateAtom)).toMatchObject({ filename: 'notes.txt' });
    expect(await screen.findByText(/line one/)).toBeInTheDocument();
  });
});

describe('a choice', () => {
  const both = { plot: 'ma.png', genes: 'genes.tsv' };

  it('is no change of the workflow, and holds for this workflow only, whose copy has the same step ids', () => {
    runHere('one', both);
    const before = [getRuns(), store.get(canvasRunScopeAtom).workflow];
    draw();
    openFromEye('genes.tsv');
    expect([getRuns(), store.get(canvasRunScopeAtom).workflow]).toEqual(before);
    expect(store.get(canvasRunScopeAtom).workflow).toBe(before[1]);
    runHere('copy', both, {}, 'wf-copy');
    expect(stands()).toBe('ma.png');
    runHere('two', both);
    expect(stands()).toBe('genes.tsv');
  });

  it('is of one person in one team', () => {
    signIn(personOf('user'));
    runInCloud('one', { a: ['ma.png', 'genes.tsv'] });
    draw();
    openFromEye('genes.tsv');
    signIn(personOf('another'));
    expect(stands()).toBe('ma.png');
    openFromEye('ma.png');
    signIn(personOf('user', 'other-team'));
    act(() => store.set(cloudNodeOutputsAtom, { ...store.get(cloudNodeOutputsAtom) }));
    expect(stands()).toBe('ma.png');
    signIn(personOf('user'));
    expect(stands()).toBe('genes.tsv');
  });

  it.each([
    ['is full', 'setItem'], ['is absent', 'getItem'],
  ] as const)('holds while the page is open where the storage %s', (_, call) => {
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new DOMException('no', 'QuotaExceededError'); });
    if (call === 'getItem') vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => { throw new DOMException('no', 'SecurityError'); });
    runHere('one', both, {}, `wf-${call}`);
    draw();
    openFromEye('genes.tsv');
    expect(stands()).toBe('genes.tsv');
    runHere('two', both, {}, `wf-${call}`);
    expect(stands()).toBe('genes.tsv');
  });

  it('goes with a draft that gets its row in the cloud', () => {
    runHere('one', both, {}, 'draft-of-results');
    draw();
    openFromEye('genes.tsv');
    act(() => workflowDocuments.rename('draft-of-results', 'row-of-results'));
    runHere('two', both, {}, 'row-of-results');
    expect(stands()).toBe('genes.tsv');
  });

  it('is kept for some hundred steps, and the one not used for longest goes first', () => {
    const entry = (index: number) => [`wf-${index}`, 'a', 'a/genes.tsv', 'table'];
    localStorage.setItem(RESULT_CHOICE_KEY, JSON.stringify(Array.from({ length: RESULT_CHOICE_LIMIT }, (_, index) => entry(index))));
    // To look at a step uses its choice.
    runHere('one', both, {}, 'wf-0');
    draw();
    expect(stands()).toBe('genes.tsv');
    runHere('two', both, {}, 'wf-new');
    openFromEye('genes.tsv');
    const kept = (JSON.parse(localStorage.getItem(RESULT_CHOICE_KEY)!) as string[][]).map(([workflowId]) => workflowId);
    expect(kept).toHaveLength(RESULT_CHOICE_LIMIT);
    expect(kept).toContain('wf-0');
    expect(kept).toContain('wf-new');
    expect(kept).not.toContain('wf-1');
  });

  it('is not read from what is damaged', () => {
    for (const raw of ['{', '{"a":1}', '[null]', '[["wf","a",3,"table"],["wf","a","a/genes.tsv","page"]]']) {
      localStorage.setItem(RESULT_CHOICE_KEY, raw);
      runHere('one', both);
      draw();
      expect(stands(), raw).toBe('ma.png');
      cleanup();
    }
  });
});

describe('a click', () => {
  it('opens a picture among the others of the step, and the second one of a double click nothing more', () => {
    runHere('one', { one: 'one.png', genes: 'genes.tsv', two: 'two.png' });
    const entered = vi.fn();
    render(<ReactFlowProvider><div onDoubleClick={entered}><section aria-label="a"><NodeResults viewId="a" nodeId="a" /></section></div></ReactFlowProvider>);
    next();
    const picture = step().querySelector('img')!;
    fireEvent.click(picture, { detail: 1 });
    expect(store.get(lightboxImagesAtom).map(image => image.filename)).toEqual(['one.png', 'two.png']);
    expect(store.get(lightboxIndexAtom)).toBe(1);
    act(() => store.set(lightboxOpenAtom, false));
    fireEvent.click(picture, { detail: 2 });
    fireEvent.doubleClick(picture);
    expect(store.get(lightboxOpenAtom)).toBe(false);
    expect(entered).not.toHaveBeenCalled();
  });
});

describe('the start of a file', () => {
  it('is all that is asked for, once for a run and a file', async () => {
    runHere('asked-once', { genes: 'genes.tsv' });
    draw();
    await screen.findByText('G1');
    expect(fetchMock).toHaveBeenCalledOnce();
    expect(new Headers(fetchMock.mock.calls[0][1]!.headers).get('Range')).toBe('bytes=0-65535');
    cleanup();
    draw();
    expect(await screen.findByText('G1')).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledOnce();
    runHere('asked-again', { genes: 'genes.tsv' });
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
  });

  it('is asked of the website with the exact key, and no more of it', async () => {
    signIn(personOf('user'));
    runInCloud('one', { a: ['deep/my genes&1.tsv'] });
    draw();
    await screen.findByText('G1');
    expect(starts()).toEqual([['team/one/a/deep/my genes&1.tsv', '65536']]);
    expect(start.mock.calls[0][1]).toMatchObject({ headers: { 'x-team-id': 'team' } });
    expect(getCloudOutputPreview).not.toHaveBeenCalled();
  });

  it('is not read on where the engine sends the whole file, and a line of a megabyte stays short', async () => {
    let sent = 0;
    fetchMock.mockImplementation(async () => new Response(new ReadableStream({
      pull(controller) {
        sent += 1;
        controller.enqueue(new Uint8Array(32 * 1024).fill(65));
        if (sent === 64) controller.close();
      },
    })));
    localStorage.setItem(RESULT_CHOICE_KEY, JSON.stringify([['wf', 'a', 'a/long.txt', 'text']]));
    runHere('one', { long: 'long.txt' });
    draw();
    const line = await screen.findByText(/^A+$/);
    expect(line.textContent!.length).toBeLessThanOrEqual(500);
    expect(sent).toBeLessThan(6);
    expect(step()).toHaveTextContent('There is more: open it to see it');
  });

  it('has at most twelve columns on the step and says how many more there are', async () => {
    const row = (head: string) => Array.from({ length: 3000 }, (_, column) => `${head}${column}`).join('\t');
    FILES['wide.tsv'] = `${row('c')}\n${row('1.')}\n${row('2.')}\n`;
    runHere('one', { wide: 'wide.tsv' });
    draw();
    await screen.findByText('c11');
    expect(screen.getAllByRole('columnheader')).toHaveLength(12);
    expect(screen.getAllByRole('cell')).toHaveLength(24);
    expect(step().querySelector('.bio-node-preview-footer')).toHaveTextContent(/^\+2988 more columns$/);
  });

  it('says so when more rows follow that nobody counted, and shows the lines of a file whose remarks fill the part', () => {
    expect(tableHead('a\tb\n1\t2\n3', true, 5, 'x.tsv')).toMatchObject({ more: null, table: { rows: [['1', '2']] } });
    // The names of the columns alone are longer than the part: how many there are is not known.
    const names = Array.from({ length: 50 }, (_, column) => `c${column}`).join('\t');
    const head = tableHead(names, true, 5, 'x.tsv');
    expect(head.table?.header).toHaveLength(12);
    expect(head.moreColumns).toBeUndefined();
    expect(tableHead('chr1\t5\t9\tpeak\n', false, 5, 'x.bed').table).toEqual({ header: ['chrom', 'start', 'end', 'name'], rows: [['chr1', '5', '9', 'peak']] });
    expect(tableHead(`a\n${'x'.repeat(5000)}\n`, false, 5).table!.rows[0][0]).toHaveLength(80);
  });

  it('shows the remarks of a VCF as lines where no row is in the part', async () => {
    signIn(personOf('user'));
    start.mockResolvedValue(asText('##fileformat=VCFv4.2\n##contig=<ID=chr1>\n##con', true));
    runInCloud('one', { a: ['calls.vcf'] });
    draw();
    expect(await screen.findByText(/##fileformat=VCFv4.2/)).toBeInTheDocument();
  });

  it('is read only for steps in sight, two at a time', async () => {
    vi.stubGlobal('IntersectionObserver', Sight);
    signIn(personOf('user'));
    const sends: ((start: CloudStart) => void)[] = [];
    start.mockImplementation(() => new Promise(resolve => { sends.push(resolve as never); }));
    runInCloud('one', { a: ['a.tsv'], b: ['b.tsv'], c: ['c.tsv'], d: ['d.tsv'] });
    draw('a', 'b', 'c', 'd');
    expect(start).not.toHaveBeenCalled();
    for (const id of ['a', 'b', 'c', 'd']) Sight.set(id, true);
    await waitFor(() => expect(starts().map(([key]) => key)).toEqual(['team/one/a/a.tsv', 'team/one/b/b.tsv']));
    Sight.set('c', false);
    await act(async () => sends[0](asText(TABLE)));
    await waitFor(() => expect(starts().map(([key]) => key)).toEqual(['team/one/a/a.tsv', 'team/one/b/b.tsv', 'team/one/d/d.tsv']));
    // A picture of this computer waits for somebody to see it, too.
    signIn({ editorMode: false } as CloudConfig);
    act(() => store.set(cloudNodeOutputsAtom, {}));
    runHere('two', { plot: 'ma.png' });
    expect(step().querySelector('img')).toBeNull();
    Sight.set('a', true);
    expect(step().querySelector('img')).not.toBeNull();
  });

  it('has the room of the table before it is there', async () => {
    signIn(personOf('user'));
    let send: (start: CloudStart) => void = () => {};
    start.mockImplementation(() => new Promise(resolve => { send = resolve as never; }));
    runInCloud('one', { a: ['genes.tsv'] });
    draw();
    const room = step().querySelector('.bio-node-preview-start')!;
    expect(room).toHaveAttribute('data-rows');
    expect(room).toHaveTextContent('Loading...');
    await waitFor(() => expect(start).toHaveBeenCalled());
    await act(async () => send(asText(TABLE)));
    await screen.findByText('G1');
    expect(step().querySelector('.bio-node-preview-start')).toBe(room);
  });

  it('draws a step again only when its own results changed', async () => {
    runHere('one', { genes: 'genes.tsv' });
    draw();
    const cell = await screen.findByText('G1');
    const changes: MutationRecord[] = [];
    const observer = new MutationObserver(records => changes.push(...records));
    observer.observe(step(), { subtree: true, childList: true, attributes: true, characterData: true });
    act(() => setRuns(runs => [...runs.map(run => ({ ...run })), { ...base, run_id: 'x', workflow_id: 'elsewhere', execution_plan: [] } as unknown as RunRecord]));
    await act(async () => {});
    expect(changes).toEqual([]);
    expect(cell).toBeInTheDocument();
    observer.disconnect();
  });
});

describe('the arrows', () => {
  it('stand above what differs in height, so that they stay under the pointer', () => {
    runHere('one', { plot: 'ma.png', genes: 'genes.tsv', notes: 'notes.txt' });
    draw();
    for (let time = 0; time < 3; time += 1) {
      const pager = step().querySelector('.bio-node-preview-pager')!;
      expect(pager.previousElementSibling).toHaveClass('bio-node-preview-bar');
      expect(pager.nextElementSibling).toHaveClass('bio-node-preview-body');
      next();
    }
  });
});

describe('a page with the name of one of the engine', () => {
  it('has a button when a tool wrote it, under the name of the file', async () => {
    signIn(personOf('user'));
    FILES['table.html'] = '<title>QC report of my tool</title><h1>QC report of my tool</h1><p>All is well.</p><table><tr><td>menu</td><td>Home</td></tr></table>';
    runInCloud('one', { a: ['table.html'] });
    draw();
    expect(await screen.findByRole('button', { name: 'Open report' })).toBeInTheDocument();
    expect(stands()).toBe('table.html');
    expect(step()).not.toHaveTextContent('menu');
  });
});

describe('a result that is not compared with the workflow yet', () => {
  it('is hidden for a moment once, and not again with every arrow', () => {
    runHere('one', { plot: 'ma.png', genes: 'genes.tsv' });
    draw();
    // The style sheet hides the parts of a marked frame for 0.8 s from when they are there.
    expect(step().querySelector('.bio-node-preview')).toHaveAttribute('data-unchecked');
    const parts = () => [...step().querySelector('.bio-node-preview')!.children];
    const before = parts();
    next();
    expect(stands()).toBe('genes.tsv');
    expect(parts()).toEqual(before);
    parts().forEach((part, index) => expect(part).toBe(before[index]));
  });
});

describe('what cannot be shown', () => {
  beforeEach(() => signIn(personOf('user')));

  it.each([
    ['an older website knows no such way', () => Promise.reject(new WebsiteApiError('Not found', 404))],
    ['the file holds no text', async () => ({ kind: 'none', reason: 'binary', size: 40 })],
  ])('is named without an error when %s', async (_, answer) => {
    start.mockImplementation(answer as never);
    runInCloud('one', { a: ['genes.tsv'] });
    draw();
    await waitFor(() => expect(step().querySelector('.bio-node-preview-start')).toBeNull());
    expect(stands()).toBe('genes.tsv');
    expect(step().textContent).not.toMatch(/could not|loading|retry/i);
    expect(screen.queryByRole('button', { expanded: true })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Open genes.tsv' }));
    expect(store.get(cloudPreviewSelectionAtom)).not.toBeNull();
  });

  describe('because it was refused for now', () => {
    beforeEach(() => vi.useFakeTimers());
    afterEach(() => vi.useRealTimers());
    const pass = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));

    it.each([
      ['too many requests', new WebsiteApiError('Rate limit exceeded', 429, 20_000), 20_000, false],
      ['a store that is busy', new WebsiteApiError('Storage is busy', 503), 3_000, false],
      ['a chat that names no status', new Error('BioNodulo rate limit reached. Wait before retrying.'), 3_000, true],
    ])('is asked for again by itself after a while: %s', async (_, refusal, wait, chat) => {
      if (chat) installMcpRuntime({} as McpCloudRuntime);
      start.mockRejectedValueOnce(refusal);
      runInCloud(`refused-${wait}-${chat}`, { a: ['genes.tsv'] });
      draw();
      await pass(wait - 1);
      expect(start).toHaveBeenCalledOnce();
      expect(step()).toHaveTextContent('Loading...');
      await pass(1);
      expect(start).toHaveBeenCalledTimes(2);
      expect(screen.getByText('G1')).toBeInTheDocument();
    });

    it('says so after the third time, asks once for an answer that stays, and no more for a run that is gone', async () => {
      start.mockRejectedValue(new WebsiteApiError('Rate limit exceeded', 429));
      runInCloud('refused-for-long', { a: ['genes.tsv'] });
      draw();
      await pass(60_000);
      expect(start).toHaveBeenCalledTimes(4);
      expect(screen.getByText('Could not load preview')).toBeInTheDocument();
      start.mockClear();
      start.mockRejectedValue(new WebsiteApiError('The file is another one', 409));
      runInCloud('refused-for-good', { a: ['genes.tsv'] });
      await pass(60_000);
      expect(start).toHaveBeenCalledOnce();
      start.mockClear();
      start.mockRejectedValue(new WebsiteApiError('Rate limit exceeded', 429));
      runInCloud('refused-and-gone', { a: ['genes.tsv'] });
      await pass(0);
      act(() => store.set(cloudNodeOutputsAtom, {}));
      await pass(60_000);
      expect(start).toHaveBeenCalledOnce();
    });
  });

  it('is a picture of this computer that is being written: it is asked for twice more before that is said', () => {
    vi.useFakeTimers();
    try {
      signIn({ editorMode: false } as CloudConfig);
      runHere('one', { plot: 'ma.png' });
      draw();
      const fail = () => fireEvent.error(step().querySelector('img')!);
      for (let time = 0; time < 2; time += 1) {
        fail();
        expect(step().querySelector('img')).toBeNull();
        expect(step()).not.toHaveTextContent('Could not load');
        act(() => { vi.advanceTimersByTime(1000); });
      }
      fail();
      expect(step()).toHaveTextContent('Could not load this picture.');
      act(() => { vi.advanceTimersByTime(10_000); });
      expect(step().querySelector('img')).toBeNull();
      fireEvent.click(screen.getByRole('button', { name: 'Retry' }));
      expect(step().querySelector('img')).not.toBeNull();
    } finally {
      vi.useRealTimers();
    }
  });

  it('says that a file is empty, and that it could not be read, with a way to ask again', async () => {
    start.mockResolvedValueOnce({ kind: 'none', reason: 'empty', size: 0 });
    runInCloud('one', { a: ['genes.tsv'] });
    draw();
    expect(await screen.findByText('This file is empty.')).toBeInTheDocument();
    start.mockRejectedValueOnce(new WebsiteApiError('Storage gave another file', 409));
    runInCloud('two', { a: ['genes.tsv'] });
    expect(await screen.findByText('Could not load preview')).toHaveAttribute('title', 'Storage gave another file');
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }));
    expect(await screen.findByText('G1')).toBeInTheDocument();
  });

  it('is a page alone: a button opens it', () => {
    runInCloud('one', { a: ['report.html', 'reads.bam'] });
    draw();
    expect(document.querySelector('iframe')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Open report' }));
    expect(store.get(cloudPreviewSelectionAtom)).toMatchObject({ output: { name: 'report.html' } });
    expect(start).not.toHaveBeenCalled();
  });

  it('is a picture over a megabyte in a chat', () => {
    installMcpRuntime({} as McpCloudRuntime);
    act(() => store.set(cloudNodeOutputsAtom, { a: { runId: 'one', outputs: [output('one', 'a', 'ma.png', 1_500_000)] } }));
    draw();
    expect(step()).toHaveTextContent('Too large to show here (1.4 MB).');
    expect(start).not.toHaveBeenCalled();
  });
});

describe('the files of a run on this computer', () => {
  const files = { report: 'report.html', log: 'tool.log', rows: 812, table: 'genes.tsv', plot: 'ma.png', bam: 'reads.bam' };

  it('are named in the order in which the step shows them, as after a cloud run, and the rest is in the list of the eye', () => {
    runHere('one', files);
    draw();
    expect(named()).toEqual(['ma.png', 'genes.tsv']);
    expect(step().querySelector('.node-run-output-value')).toHaveTextContent('812');
    fireEvent.click(screen.getByRole('button', { name: '+3 more' }));
    expect(store.get(nodeLogsTargetAtom)).toBeNull();
    expect(within(screen.getByRole('menu')).getAllByRole('menuitem')).toHaveLength(5);
    fireEvent.click(screen.getByRole('menuitem', { name: 'tool.log' }));
    expect(store.get(htmlPreviewStateAtom)).toMatchObject({ filename: 'tool.log' });
    expect(stands()).toBe('tool.log');
  });

  it('leave "+N more" to the log where a value is among the rest, which only the log has', () => {
    runHere('one', { plot: 'ma.png', table: 'genes.tsv', log: 'tool.log', rows: 812 });
    draw();
    fireEvent.click(screen.getByRole('button', { name: '+1 more' }));
    expect(store.get(nodeLogsTargetAtom)).toBe('a');
    act(() => store.set(nodeLogsTargetAtom, null));
  });
});

describe('the files of a cloud run', () => {
  beforeEach(() => signIn(personOf('user')));

  it('are named on the step with their size, three of them, and the rest is in the list of the eye', () => {
    runInCloud('one', { a: ['reads.bam', 'notes.txt', 'genes.tsv', 'ma.png', 'calls.vcf.gz'] });
    draw();
    expect(named()).toEqual(['ma.png', 'genes.tsv', 'notes.txt']);
    expect(step().querySelector('.node-run-output-size')).toHaveTextContent('40 B');
    fireEvent.click(screen.getByRole('button', { name: '+2 more' }));
    expect(within(screen.getByRole('menu')).getAllByRole('menuitem')).toHaveLength(5);
    fireEvent.click(screen.getByRole('menuitem', { name: 'notes.txt' }));
    expect(stands()).toBe('notes.txt');
  });

  it('are told apart by their folder, and opened by their name', () => {
    runInCloud('one', { a: ['first/genes.tsv', 'second/genes.tsv'] });
    draw();
    expect(named()).toEqual(['first/genes.tsv', 'second/genes.tsv']);
    fireEvent.click(screen.getByRole('button', { name: 'second/genes.tsv' }));
    expect(store.get(cloudPreviewSelectionAtom)).toMatchObject({ output: { key: 'team/one/a/second/genes.tsv' } });
    expect(step()).toHaveTextContent('2 of 2');
  });
});

describe('a cloud run sent from the desktop app', () => {
  const desktop = { editorMode: false, accountUrl: 'https://site.example', user: null, team: null } as unknown as CloudConfig;

  it('shows its results to the account it belongs to, until the workflow runs on this computer again', async () => {
    signIn(desktop);
    runInCloud('one', { a: ['genes.tsv'], b: ['other.tsv'] }, 'wf', false);
    draw('a', 'b');
    expect(stands()).toBeNull();
    act(() => store.set(authUserAtom, { id: 'me', kind: 'account' } as never));
    expect(stands()).toBe('genes.tsv');
    await waitFor(() => expect(starts()[0]).toEqual(['team/one/a/genes.tsv', '65536']));
    runHere('two', { plot: 'ma.png' });
    expect(stands()).toBe('ma.png');
    expect(stands('b')).toBe('other.tsv');
    act(() => store.set(authUserAtom, null));
    expect(stands('b')).toBeNull();
  });
});

describe('the window of a result of a cloud run', () => {
  const open = (name: string, size: number) => {
    signIn(personOf('user'));
    runInCloud('one', { a: [name] });
    const [only] = store.get(cloudNodeOutputsAtom).a.outputs;
    act(() => store.set(cloudPreviewSelectionAtom, { runId: 'one', scope: 'bionodulo.cloud.logs.user.team', output: { ...only, size } }));
    render(<CloudOutputPreviewModal />);
  };

  it.each([['genes.tsv', 9_000_000], ['calls.vcf', 300], ['tool.log', 300]])('shows the start of %s and says that it goes on, with Download', async (name, size) => {
    start.mockResolvedValue({ ...asText('a\tb\n1\t2\n3\t', true), size } as never);
    open(name, size);
    expect(await screen.findByText(/This is only the start of the file\. Download gives the whole file\./)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Download' })).toBeInTheDocument();
    expect(starts()).toEqual([[`team/one/a/${name}`, '1048576']]);
    expect(getCloudOutputPreview).not.toHaveBeenCalled();
  });

  it('lets a small file of such a kind be edited, but not one in a chat, where it can be masked', async () => {
    start.mockResolvedValue(asText('chr1\t5\t9\n'));
    open('peaks.bed', 9);
    expect(await screen.findByRole('button', { name: 'Edit' })).toBeEnabled();
    cleanup();
    installMcpRuntime({} as McpCloudRuntime);
    open('genes.tsv', 9);
    expect(await screen.findByRole('table')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Edit' })).toBeNull();
  });

  it('says of a file without an ending what it is, asks nothing for a BAM, and keeps its sentence with an older website', async () => {
    start.mockResolvedValueOnce({ kind: 'none', reason: 'binary', size: 300 });
    open('counts', 300);
    expect(await screen.findByRole('alert')).toHaveTextContent('This file is no text, table or picture');
    cleanup();
    start.mockClear();
    open('reads.bam', 300);
    expect(await screen.findByRole('alert')).toHaveTextContent('A result of this kind cannot be shown here');
    expect(start).not.toHaveBeenCalled();
    cleanup();
    start.mockRejectedValueOnce(new WebsiteApiError('Not found', 404));
    open('genes.tsv', 9_000_000);
    expect(await screen.findByRole('alert')).toHaveTextContent('exceeds the 2 MiB preview limit');
  });
});
