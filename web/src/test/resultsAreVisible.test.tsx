// What a run gives back can be seen: a result opens in a window that shows it
// or says why not, a preview step shows the first rows or lines, a run lists
// its files by step, and a result from before the last change says so. The
// engine's half is in tests/ux/test_results_are_visible.py.
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { ReactFlowProvider } from '@xyflow/react';
import { Provider, createStore, getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import headPages from '../../../tests/fixtures/head_pages.json';
import { EDIT_COMMANDS } from '../commands/definitions/edit';
import { typedPath } from '../components/canvas/FileParamControl';
import NodePreview from '../components/canvas/NodePreview';
import '../components/canvas/previewStart';
import HtmlPreviewModal from '../components/modals/HtmlPreviewModal';
import { FILE_START_BYTES, decodeText } from '../components/modals/fileStart';
import NodeRunBadge from '../features/runFeedback/NodeRunBadge';
import { shortPaths, staleNodes, workflowLinksHashes, workflowParamsHashes } from '../features/runFeedback/runResults';
import { runFiles } from '../features/runs/runFiles';
import { setLanguage } from '../i18n';
import { htmlPreviewStateAtom } from '../state/lightboxAtoms';
import { browserStorageScopeAtom } from '../state/ownership';
import { canvasRunScopeAtom, runsAtom } from '../state/runs';
import type { RunRecord, Workflow } from '../types';
import { LOCAL_BROWSER_STORAGE_SCOPE } from '../utils/browserStorageScope';
import { parseDelimitedPreview, readHeadPage, tableHead } from '../utils/fileHead';

const fetchMock = vi.fn<(url: string, init?: RequestInit) => Promise<Response>>();

beforeEach(async () => {
  await setLanguage('en');
  getDefaultStore().set(browserStorageScopeAtom, LOCAL_BROWSER_STORAGE_SCOPE);
  fetchMock.mockReset();
  vi.stubGlobal('fetch', fetchMock);
});
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.unstubAllGlobals();
});

const answers = (body: BodyInit | null, init?: ResponseInit) => fetchMock.mockImplementation(async () => new Response(body, init));

function open(filename: string, more: { page?: string } = {}) {
  return render(<HtmlPreviewModal src={`/api/previews/r/n?path=${filename}`} filename={filename} path={`D:/runs/r/n/${filename}`} onClose={vi.fn()} {...more} />);
}

describe('the window that shows a result', () => {
  it.each(['genes.tsv', 'genes.csv'])('shows %s as a table and saves it under its name', async filename => {
    answers(filename.endsWith('.tsv') ? 'gene\tcount\nTP53\t12\nMYC\t900\n' : 'gene,count\n"TP53, wild type",12\nMYC,900\n');
    const clicked: HTMLAnchorElement[] = [];
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) { clicked.push(this); });
    open(filename);
    const table = await screen.findByRole('table');
    expect(within(table).getAllByRole('columnheader').map(cell => cell.textContent)).toEqual(['gene', 'count']);
    expect(within(table).getAllByRole('row')[1].textContent).toBe(filename.endsWith('.tsv') ? 'TP5312' : 'TP53, wild type12');
    expect(screen.getByText('2 rows, 2 columns')).toBeInTheDocument();
    expect(document.querySelector('iframe')).toBeNull();
    // Only a part is asked for: a result can be larger than the memory of the browser.
    expect(new Headers(fetchMock.mock.lastCall![1]!.headers).get('Range')).toBe(`bytes=0-${FILE_START_BYTES - 1}`);
    fireEvent.click(screen.getByRole('button', { name: 'Download' }));
    expect(clicked[0].download).toBe(filename);
  });

  it('shows the start of a large table, without the row that breaks off, and says that it goes on', async () => {
    answers('id\n1\n2\n3', { status: 206, headers: { 'Content-Range': 'bytes 0-7/9000' } });
    open('big.tsv');
    expect(await screen.findByText('2 rows, 1 column. This is only the start of the file. Download gives the whole file.')).toBeInTheDocument();
    expect(screen.queryByText('3')).toBeNull();
  });

  it('stops reading where the server sends the whole of a large file', async () => {
    answers(new Uint8Array(FILE_START_BYTES + 10).fill(97));
    open('big.log');
    expect(await screen.findByText('This is only the start of the file. Download gives the whole file.')).toBeInTheDocument();
    // Of a line of many millions of letters only the part in sight is drawn.
    expect(document.querySelector('.file-text')!.textContent!.length).toBeLessThan(1_000_000);
  });

  it('shows any other text line by line', async () => {
    answers('>seq1\nACGT\n');
    open('tp53.fasta');
    await waitFor(() => expect([...document.querySelectorAll('.file-text-line')].map(line => line.textContent)).toEqual(['>seq1', 'ACGT']));
  });

  it.each([
    ['reads.bam', new Uint8Array([31, 139, 8, 0]), 200, /^This file is no text, table or picture/, true],
    ['empty.tsv', null, 416, 'This file is empty.', true],
    ['genes.tsv', null, 500, /could not be read/, true],
    ['alphafold_db', null, 415, /^This is a folder/, false],
    ['gone.tsv', null, 404, /no longer where the run left it/, false],
    ['far.tsv', null, 403, /outside the folders of the app/, false],
  ])('says of %s in a sentence that it cannot be shown', async (filename, body, status, sentence, saved) => {
    answers(body, { status });
    open(filename);
    expect(await screen.findByText(sentence)).toBeInTheDocument();
    // Download and Open are offered where the engine can hand the file out, its place where it cannot.
    expect(screen.queryAllByRole('button', { name: 'Download' })).toHaveLength(saved ? 1 : 0);
    expect(screen.queryAllByRole('button', { name: 'Open' })).toHaveLength(saved ? 1 : 0);
    expect(screen.queryAllByRole('button', { name: 'Copy path' })).toHaveLength(saved ? 0 : 1);
  });

  it('says of a PDF that a tab shows it, which a sandboxed frame does not', () => {
    open('paper.pdf');
    expect(screen.getByText(/^A PDF cannot be shown in this window/)).toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalled();
    expect(document.querySelector('iframe')).toBeNull();
  });

  it("falls back to the engine's page of the first lines where the file may not be read", async () => {
    answers(null, { status: 403 });
    open('far.fasta', { page: '/api/previews/r/n?path=head_preview.html' });
    await waitFor(() => expect(document.querySelector('iframe')).toHaveAttribute('src', '/api/previews/r/n?path=head_preview.html'));
    expect(document.querySelector('iframe')).toHaveAttribute('sandbox', 'allow-scripts');
  });

  it('reads the texts that spreadsheets on Windows write', () => {
    expect(decodeText(new Uint8Array([74, 111, 115, 0xe9]), false)?.text).toBe('José');
    expect(decodeText(new Uint8Array([0xff, 0xfe, 65, 0, 9, 0]), false)?.text).toBe('A\t');
    // A part can break off inside a character; a whole file cannot.
    expect(decodeText(new Uint8Array([65, 0xc3]), true)?.text).toBe('A');
    expect(decodeText(new Uint8Array([31, 139, 8, 7]), false)).toBeNull();
  });
});

describe('the start of a table', () => {
  it('keeps a delimiter, a quote and a line break inside a quoted cell', () => {
    const table = parseDelimitedPreview('name,note\n"Smith, J","said ""hi"""\nX,"two\nlines"\n5" pipe,2\n"open,3\n');
    expect(table.rows).toEqual([['Smith, J', 'said "hi"'], ['X', 'two\nlines'], ['5" pipe', '2'], ['"open', '3']]);
    expect(parseDelimitedPreview('a;b\n1;2\n').rows).toEqual([['1', '2']]);
  });

  it('does not count the rows of a part as those of the file', () => {
    expect(tableHead('a\n1\n2\n3', true, 1)).toMatchObject({ table: { header: ['a'], rows: [['1']] }, more: null });
    expect(tableHead('a\n1\n2\n3', false, 1).more).toBe(2);
  });
});

describe('a preview step', () => {
  const page = (name: keyof typeof headPages) => readHeadPage(headPages[name], false, 5, 8);

  it("shows rows and lines out of the engine's pages, and the name of the file they are of", () => {
    expect(page('table')).toEqual({
      title: 'genes.tsv', lines: null, more: 3,
      table: { header: ['gene', 'sample', 'count'], rows: [1, 2, 3, 4, 5].map(row => [`G${row}`, `s<${row}>`, `${row * 10}`]) },
    });
    expect(page('table, first rows')).toMatchObject({ more: null, table: { rows: [['G1', 's<1>', '10'], ['G2', 's<2>', '20'], ['G3', 's<3>', '30']] } });
    expect(page('text')).toMatchObject({ title: 'genes.fasta', table: null, more: null });
    expect(page('text')?.lines?.slice(0, 2)).toEqual(['>seq1 a & b', 'ACGTA']);
    expect(page('text, first lines')).toMatchObject({ lines: ['>seq1 a & b', 'ACGTA', '>seq2 a & b'], more: null });
    expect(page('head of a text')).toMatchObject({ title: 'genes.fasta' });
    expect(page('head of a packed file')).toMatchObject({ title: 'reads.bam', table: { header: [], rows: [['File', 'reads.bam'], ['Size', '64 B'], ['Type', 'binary .bam']] } });
    expect(readHeadPage('<h1>MultiQC</h1><div><table><tr><td>1</td></tr></table></div>', false, 5, 8)).toBeNull();
  });

  it('does not count the rows of a page that was read in part, nor shows a row that broke off', () => {
    const whole = headPages.table;
    const at = (text: string) => whole.slice(0, whole.indexOf(text) + text.length);
    expect(readHeadPage(at('<td>G8'), true, 5, 8)).toMatchObject({ more: null, table: { rows: { length: 5 } } });
    const few = readHeadPage(at('<td>G3</td><td>s'), true, 5, 8);
    expect(few?.more).toBeNull();
    expect(few?.table?.rows.map(([gene]) => gene)).toEqual(['G1', 'G2']);
    // Broken off among the names of the columns, nobody knows how many there are.
    const names = `<title>wide.tsv</title><h1>wide.tsv - showing 5 data row(s)</h1><table><thead><tr>${'<th>name</th>'.repeat(20)}<th>na`;
    expect(readHeadPage(names, true, 5, 8)?.moreColumns).toBeUndefined();
  });

  it('takes no page for one of the engine that only has its name', () => {
    const table = '<table><tbody><tr><td>menu</td><td>Home</td></tr></tbody></table>';
    for (const html of [
      `<title>QC</title><h1>QC</h1><p>All is well.</p>${table}`, `<title>QC</title><h1>QC</h1>${table}<p>All is well.</p>`,
      `<title>QC</title><h1>Another heading</h1>${table}`, `<title>QC</title>${table}`, `<h1>QC</h1>${table}`,
    ]) expect(readHeadPage(html, false, 5, 8), html).toBeNull();
    expect(readHeadPage(`<title>a  b.tsv</title><h1>a  b.tsv - showing 1 data row(s)</h1>${table}`, false, 5, 8)?.title).toBe('a b.tsv');
  });

  const store = getDefaultStore();
  const workflow = {
    id: 'wf', edges: [{ id: 'e', from: { node: 'filter', output: 'table' }, to: { node: 'view', input: 'file' } }],
    nodes: [{ id: 'filter', type: 'filter_rows', params: { value: 100 } }, { id: 'view', type: 'table_preview', params: {} }],
  } as unknown as Workflow;
  const run = (previews: Record<string, string>, patch: Partial<RunRecord> = {}): RunRecord => ({
    run_id: 'r', workflow_id: 'wf', status: 'completed', workflow_name: '', execution_plan: ['filter', 'view'],
    node_statuses: ['filter', 'view'].map(node_id => ({ node_id, status: 'cached' })), node_outputs: {}, previews, artifacts: {},
    node_params_hash: workflowParamsHashes(workflow), node_links_hash: workflowLinksHashes(workflow), ...patch,
  });
  const draw = (runs: RunRecord[], open = workflow) => {
    store.set(runsAtom, runs);
    store.set(canvasRunScopeAtom, { workflow: open, editorMode: false, cloudSources: new Map() });
    return render(<ReactFlowProvider><NodeRunBadge nodeId="view" /><NodePreview nodeId="view" /></ReactFlowProvider>);
  };
  afterEach(() => act(() => {
    store.set(runsAtom, []);
    store.set(htmlPreviewStateAtom, null);
    store.set(canvasRunScopeAtom, { workflow: null, editorMode: false, cloudSources: new Map() });
  }));

  it('shows its rows on the step instead of a chip, and opens the whole page', async () => {
    answers(headPages.table);
    draw([run({ view: '/runs/one/view/table.html' })]);
    expect(await screen.findByText('G1')).toBeInTheDocument();
    expect(screen.getByText('+3 more rows')).toBeInTheDocument();
    expect(screen.queryByText('Open report')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Open genes.tsv' }));
    expect(store.get(htmlPreviewStateAtom)).toMatchObject({ title: 'genes.tsv', filename: 'table.html' });
  });

  it('keeps the page the engine makes of any file closed until it is asked for', async () => {
    answers('>seq1\nACGT\n');
    draw([run({ view: '/runs/two/view/_head_preview/head_preview.html' }, { node_outputs: { view: { sequence: '/runs/two/view/genes.fasta' } } })]);
    const name = await screen.findByText('genes.fasta');
    // Folded, it is not even read.
    expect(screen.queryByText(/>seq1/)).toBeNull();
    expect(fetchMock).not.toHaveBeenCalled();
    fireEvent.click(name);
    expect(await screen.findByText(/>seq1/)).toBeInTheDocument();
    // It opens the file itself, which Download then hands out under its name.
    fireEvent.click(screen.getByRole('button', { name: 'Open genes.fasta' }));
    expect(store.get(htmlPreviewStateAtom)).toMatchObject({ filename: 'genes.fasta', path: '/runs/two/view/genes.fasta' });
  });

  it("takes the lines from the engine's page where the app may not read the file, and names a page after its file when nothing else is known", async () => {
    fetchMock.mockImplementation(async url => (url.includes('head_preview') ? new Response(headPages['head of a text']) : new Response(null, { status: 403 })));
    const previews = { view: '/runs/far/view/_head_preview/head_preview.html' };
    draw([run(previews, { node_outputs: { view: { sequence: '/data/genes.fasta' } } })]);
    fireEvent.click(screen.getByRole('button', { name: /genes\.fasta/, expanded: false }));
    expect(await screen.findByText(/>seq1/)).toBeInTheDocument();
    cleanup();
    // The page shows another file of the step than this one.
    draw([run(previews, { run_id: 'other', node_outputs: { view: { sequence: '/data/reads.fasta' } } })]);
    fireEvent.click(screen.getByRole('button', { name: /reads\.fasta/, expanded: false }));
    expect(await screen.findByText('Could not load preview')).toBeInTheDocument();
    cleanup();
    draw([run(previews, { run_id: 'third' })]);
    expect(await screen.findByText('genes.fasta')).toBeInTheDocument();
    expect(screen.queryByText(/>seq1/)).toBeNull();
  });

  it('shows a JSON file the same way, and only a page of its own as a chip', async () => {
    answers('{\n "a": 1\n}\n');
    draw([run({ view: '/runs/four/view/raw.json' })]);
    fireEvent.click(screen.getByRole('button', { name: /raw\.json/, expanded: false }));
    expect(await screen.findByText(/"a": 1/)).toBeInTheDocument();
    expect(screen.queryByText('Open report')).toBeNull();
    cleanup();
    draw([run({ view: '/runs/four/view/multiqc_report.html' })]);
    fireEvent.click(screen.getByText('Open report'));
    expect(store.get(htmlPreviewStateAtom)).toMatchObject({ filename: 'multiqc_report.html' });
  });

  it('says that its result is from before a change to the step in front of it', async () => {
    answers('gene\tcount\nTP53\t12\n');
    const changed = { ...workflow, nodes: [{ ...workflow.nodes[0], params: { value: 5 } }, workflow.nodes[1]] };
    draw([run({ view: '/runs/three/genes.tsv' })], changed);
    expect(await screen.findByText('TP53')).toBeInTheDocument();
    expect(document.querySelector('.node-run-badge')?.textContent).toBe('outdated');
    expect(document.querySelector('.bio-node-preview')).toHaveAttribute('data-stale', 'true');
    expect(document.querySelector('.bio-node-preview-stale')).toHaveAttribute('title', 'Made before your last change. Run again to bring it up to date.');
    act(() => store.set(canvasRunScopeAtom, { workflow, editorMode: false, cloudSources: new Map() }));
    expect(document.querySelector('.node-run-badge')?.textContent).toBe('cached');
    expect(document.querySelector('.bio-node-preview-stale')).toBeNull();
  });

  it('is outdated by another link, a bypass or a new step in between, and not by a new place or name', () => {
    const past = run({});
    const stale = (patch: Partial<Workflow>) => [...staleNodes(past, { ...workflow, ...patch })];
    const [filter, view] = workflow.nodes;
    expect(stale({ nodes: [{ ...filter, position: [9, 9], ui: { title: 'Mine' } }, view] })).toEqual([]);
    expect(stale({ nodes: [{ ...filter, ui: { bypassed: true } }, view] })).toEqual(['filter', 'view']);
    expect(stale({ edges: [] })).toEqual(['view']);
    expect(stale({ edges: [{ ...workflow.edges[0], from: { node: 'filter', output: 'rest' } }] })).toEqual(['view']);
    expect(stale({ nodes: [filter, { ...view, params: { rows: 3 } }] })).toEqual(['view']);
    // A run that nobody knows the settings of says nothing.
    expect([...staleNodes({ ...past, node_params_hash: undefined, node_links_hash: undefined }, { ...workflow, edges: [] })]).toEqual([]);
  });
});

describe('the files of a run', () => {
  it('are listed by step under their own names, without the pages made of them', () => {
    const files = runFiles({
      node_outputs: {
        search: { table: 'D:\\r\\search\\tp53.tsv', count: 3, raw: 'D:\\r\\search\\tp53.raw.json' },
        folder: { structure: '/r/folder/4HHB.cif', directory: '/r/folder' },
      },
      previews: { search: 'D:\\r\\search\\_head_preview\\head_preview.html', view: '/r/view/table.html', qc: '/r/qc/multiqc_report.html', folder: '/r/folder/_head_preview/head_preview.html' },
      artifacts: { search: 'D:\\r\\search\\tp53.tsv' },
    }, ['search', 'folder', 'view', 'qc']);
    expect(files.map(step => [step.nodeId, step.files.map(file => file.path)])).toEqual([
      ['search', ['D:\\r\\search\\tp53.tsv', 'D:\\r\\search\\tp53.raw.json']],
      ['folder', ['/r/folder/4HHB.cif', '/r/folder']],
      ['qc', ['/r/qc/multiqc_report.html']],
    ]);
  });
});

describe('what a step says and takes', () => {
  it('names the missing file where a message holds a long path', () => {
    expect(shortPaths('Input file does not exist: D:\\AI\\My Data\\run 7\\deeper\\genes.tsv')).toBe('Input file does not exist: …\\genes.tsv');
    expect(shortPaths('Source not found: C:\\ws\\runs\\"D:\\data\\counts\\genes.tsv"')).toContain('genes.tsv');
    expect(shortPaths('No such file: /home/me/projects/long/run_7/genes.tsv')).toBe('No such file: …/genes.tsv');
    for (const kept of ['Cannot open https://example.org/a/long/enough/path/x.tsv', 'reads and/or pairs', 'C:\\a\\b.tsv']) expect(shortPaths(kept)).toBe(kept);
  });

  it('takes the quotes off a pasted path', () => {
    expect(typedPath('"D:\\data\\genes.tsv"')).toBe('D:\\data\\genes.tsv');
    expect(typedPath(' "D:\\data\\genes.tsv"\n')).toBe('D:\\data\\genes.tsv');
    for (const kept of ['D:\\data\\genes.tsv', '"a" and "b"', '"']) expect(typedPath(kept)).toBe(kept);
  });

  it('leaves Ctrl+Z to the workflow in a title that still reads as it did', () => {
    const undo = EDIT_COMMANDS.find(command => command.id === 'canvas.undo')!;
    const inField = undo.allowInInputs as (field: HTMLElement) => boolean;
    render(<Provider store={createStore()}><input className="bio-title-input" defaultValue="Group" aria-label="title" /><input defaultValue="x" aria-label="other" /></Provider>);
    const title = screen.getByLabelText('title');
    expect(inField(title)).toBe(true);
    fireEvent.change(title, { target: { value: 'My group' } });
    expect(inField(title)).toBe(false);
    expect(inField(screen.getByLabelText('other'))).toBe(false);
  });
});
