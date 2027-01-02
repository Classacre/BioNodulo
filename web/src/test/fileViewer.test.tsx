// The file viewer: how it reads tables and JSON, and what a person can do in
// it. The windows it stands in and the ways to them are at the end.
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { Provider, createStore } from 'jotai';
import type { ReactNode } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { CloudFile } from '@bionodulo/contract';
import { authUserAtom, cloudConfigAtom, type CloudConfig } from '../state/appAtoms';
import CloudOutputPreviewModal from '../components/modals/CloudOutputPreviewModal';
import { FILE_START_BYTES } from '../components/modals/fileStart';
import { useCloudFilesOwner } from '../features/cloudRuns/cloudFilesOwner';
import FileViewer from '../features/fileViewer/FileViewer';
import { formattedJson, foldableLines, pathOf, readJson, shownLines, type JsonFault, type JsonLines } from '../features/fileViewer/json';
import { cellsOf, lookAtColumns, nextSorting, readTable, sortRows, type Table } from '../features/fileViewer/table';
import { viewerKind } from '../features/fileViewer/viewerKind';
import { setLanguage } from '../i18n';
import { cloudPreviewSelectionAtom } from '../state/cloudPreview';

const toast = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn(), info: vi.fn() }));
vi.mock('../state/notifications', async original => ({ ...await original<object>(), toast }));

beforeEach(async () => { await setLanguage('en'); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.restoreAllMocks(); });

const rowsOf = (table: Table) => Array.from({ length: table.rows }, (_, row) => cellsOf(table, row));

describe('the kind of a file', () => {
  it('goes by its ending, and a file it has no form for is text', () => {
    const kinds = { 'a.CSV': 'table', 'x.y.tsv': 'table', 'calls.vcf': 'table', 'genes.gtf': 'table', 'n.ipynb': 'json', 'tool.cwl.json': 'json', 'r.ndjson': 'jsonLines',
      'README.md': 'markdown', 'a.log': 'text', csv: 'text', 'calls.vcf.gz': 'text', 'x.constructor': 'text' };
    expect(Object.fromEntries(Object.keys(kinds).map(name => [name, viewerKind(name)]))).toEqual(kinds);
  });
});

describe('reading a table', () => {
  it('keeps delimiters, quotes and line breaks inside a quoted cell, and the blanks of a cell', () => {
    const table = readTable('name,note,n\r\n"Smith, J","said ""hi""",1\r\nX,"two\r\nlines",2\r\n5" pipe, a ,3\r\n"open,4,5\r\n"a"b,,6\r\n');
    expect(table.header).toEqual(['name', 'note', 'n']);
    expect(rowsOf(table)).toEqual([['Smith, J', 'said "hi"', '1'], ['X', 'two\r\nlines', '2'], ['5" pipe', ' a ', '3'], ['"open', '4', '5'], ['"a"b', '', '6']]);
  });

  it('does not take a lone quote for the start of a cell that swallows the rows behind it', () => {
    const table = readTable('id\tnote\n1\t"primer\n2\t"all of it"\n3\tx\n');
    expect(rowsOf(table)).toEqual([['1', '"primer'], ['2', 'all of it'], ['3', 'x']]);
  });

  it.each([
    ['a tab in a file called .csv', 'gene\tcount\nTP53, wild\t1\nMYC, x\t2\n', '\t'],
    ['a comma in a file with semicolons in its texts', 'a,b\nx;y,1\nx;z,2\n', ','],
    ['a semicolon beside decimal commas', 'a;b;c\n1,5;2,5;3\n3,5;1,5;4\n', ';'],
    ['a bar', 'a|b\n1|2\n', '|'],
    ['a comma inside quotes only', '"a, b";c\n"1, 2";3\n', ';'],
  ])('finds %s', (_what, text, delimiter) => {
    expect(readTable(text, 'x.csv').delimiter).toBe(delimiter);
  });

  it('reads a byte order mark, old line ends, a missing last line end and empty lines', () => {
    expect(readTable('\uFEFF"a","b"\n1,2').header).toEqual(['a', 'b']);
    expect(rowsOf(readTable('a,b\r1,2\r3,4\r'))).toEqual([['1', '2'], ['3', '4']]);
    expect(rowsOf(readTable('a,b\n\n1,2\n\n\n3,4\n\n'))).toEqual([['1', '2'], ['3', '4']]);
    // In a table of one column an empty line is an empty cell.
    expect(rowsOf(readTable('name\nx\n\ny\n\n'))).toEqual([['x'], [''], ['y']]);
    for (const nothing of ['', '\n\n', '\uFEFF']) expect(readTable(nothing)).toMatchObject({ rows: 0, columns: 0 });
  });

  it('has a column for the longest row, and one for the names of the rows that R writes without a name', () => {
    const uneven = readTable('a,b\n1\n1,2,3,4\n');
    expect(uneven).toMatchObject({ columns: 4, rows: 2 });
    expect(rowsOf(uneven)).toEqual([['1'], ['1', '2', '3', '4']]);
    expect(readTable('s1\ts2\nTP53\t1\t2\nMYC\t3\t4\n').header).toEqual(['', 's1', 's2']);
  });

  it('knows the remarks above a header from a header that begins with the same sign', () => {
    const counts = readTable('# Program:featureCounts v2.0; Command:"featureCounts" "-a" "x.gtf"\nGeneid\tLength\nTP53\t100\n');
    expect(counts.comments).toHaveLength(1);
    expect(counts.header).toEqual(['Geneid', 'Length']);
    const otus = readTable('# Constructed from biom file\n#OTU ID\ts1\nA\t1\n');
    expect(otus).toMatchObject({ comments: ['# Constructed from biom file'], header: ['OTU ID', 's1'], rows: 1 });
    expect(readTable('# made by Ada, on Monday\ngene,count\nTP53,1\n')).toMatchObject({ header: ['gene', 'count'], rows: 1 });
  });

  it('reads the tab-separated formats of genomics, whose quotes are characters', () => {
    const vcf = readTable('##fileformat=VCFv4.2\n##INFO=<ID=DP,Description="Depth, raw">\n#CHROM\tPOS\tID\nchr1\t5\t.\n', 'x.vcf');
    expect(vcf).toMatchObject({ header: ['CHROM', 'POS', 'ID'], rows: 1 });
    expect(vcf.comments).toHaveLength(2);
    const gtf = readTable('#!genome-build GRCh38\n1\thavana\tgene\t11869\t14409\t.\t+\t.\tgene_id "ENSG1"; gene_name "DDX11L1";\n', 'x.gtf');
    expect(gtf.header[8]).toBe('attributes');
    expect(cellsOf(gtf, 0)[8]).toBe('gene_id "ENSG1"; gene_name "DDX11L1";');
    const bed = readTable('track name="x"\nchr1\t0\t10\nchr1\t20\t30\n', 'x.bed');
    expect(bed).toMatchObject({ comments: ['track name="x"'], header: ['chrom', 'start', 'end'], rows: 2 });
    // Only the header of a file that found nothing.
    expect(readTable('##x\n#CHROM\tPOS\n', 'x.vcf')).toMatchObject({ header: ['CHROM', 'POS'], rows: 0 });
  });

  it('sorts numbers by value, texts as a person counts, and puts what has no value last both ways', () => {
    const table = readTable('chr,p\nchr10,1e-5\nchr2,0.5\nX,NA\nchr1,-3\nchr2,\n');
    const order = (column: number, descending: boolean) => [...sortRows(table, { column, descending })].map(row => cellsOf(table, row)[column]);
    expect(order(0, false)).toEqual(['chr1', 'chr2', 'chr2', 'chr10', 'X']);
    expect(order(1, false)).toEqual(['-3', '1e-5', '0.5', 'NA', '']);
    expect(order(1, true)).toEqual(['0.5', '1e-5', '-3', 'NA', '']);
    expect(lookAtColumns(table).map(look => look.numeric)).toEqual([false, true]);
    expect([null, { column: 1, descending: false }, { column: 1, descending: true }, { column: 0, descending: true }].map(now => nextSorting(now, 1)))
      .toEqual([{ column: 1, descending: false }, { column: 1, descending: true }, null, { column: 1, descending: false }]);
  });
});

const lines = (text: string, many = false) => readJson(text, many) as JsonLines;

describe('reading JSON', () => {
  it('formats with two spaces and changes no value', () => {
    const text = '{"id":12345678901234567890,"x":1.0,"e":1E-7,"t":"a\\u00e9\\n","l":[1,[],{}],"n":null}';
    expect(formattedJson(lines(text), false)).toBe([
      '{', '  "id": 12345678901234567890,', '  "x": 1.0,', '  "e": 1E-7,', '  "t": "a\\u00e9\\n",', '  "l": [', '    1,', '    [],', '    {}', '  ],', '  "n": null', '}', '',
    ].join('\n'));
  });

  it('writes what JSON.stringify writes, for a real file', async () => {
    const { default: pages } = await import('../../../tests/fixtures/head_pages.json');
    const text = JSON.stringify(pages);
    expect(formattedJson(lines(text), false)).toBe(`${JSON.stringify(pages, null, 2)}\n`);
  });

  it.each<[string, JsonFault['reason'], number, number]>([
    ['{\n  "a": 1\n  "b": 2\n}', 'comma', 3, 3],
    ['{"a": 1,}', 'lastComma', 1, 8],
    ['[1, 2', 'end', 1, 6],
    ["{'a': 1}", 'name', 1, 2],
    ['{"a" 1}', 'colon', 1, 6],
    ['[tru]', 'value', 1, 2],
    ['[01]', 'number', 1, 2],
    ['{"a": "x\n"}', 'text', 1, 7],
    ['["\\d"]', 'escape', 1, 3],
    ['{}\r\n{}', 'extra', 2, 1],
    ['[1}', 'comma', 1, 3],
    ['  ', 'end', 1, 3],
  ])('says of %j what is wrong and where', (text, reason, line, column) => {
    expect(readJson(text, false)).toEqual({ fault: { reason, line, column } });
  });

  it('takes the numbers Python writes that JSON does not know', () => {
    expect(lines('[NaN, Infinity, -Infinity]').count).toBe(5);
  });

  it('reads one entry for each line of a JSON Lines file', () => {
    const entries = lines('{"a":1}\n\n[2]\r\n"x"\n', true);
    expect(entries.roots).toBe(3);
    expect(shownLines(entries, foldableLines(entries, 0))).toHaveLength(3);
    expect(readJson('{"a":1}\n{"a":}\n', true)).toEqual({ fault: { reason: 'value', line: 2, column: 6 } });
  });

  it('names the place of an entry', () => {
    const text = '{"samples":[{"read count":1},{"id":[7,8]}]}';
    const read = lines(text);
    const at = (value: string) => Array.from({ length: read.count }, (_, line) => line).find(line => text.slice(read.start[line], read.end[line]) === value)!;
    expect(pathOf(read, at('1'))).toBe('$.samples[0]["read count"]');
    expect(pathOf(read, at('8'))).toBe('$.samples[1].id[1]');
    expect(pathOf(read, 0)).toBe('$');
    expect(pathOf(lines('{"a":1}\n{"a":2}', true), 4)).toBe('$[1].a');
  });

  it('survives a file that nests without end', () => {
    expect(lines('['.repeat(50_000) + ']'.repeat(50_000)).count).toBe(99_999);
    expect(readJson('['.repeat(50_000), false)).toMatchObject({ fault: { reason: 'end' } });
  });
});

const headers = () => screen.getAllByRole('columnheader').map(cell => cell.textContent);
const drawn = () => screen.getAllByRole('row').slice(1).map(row => within(row).getAllByRole('cell').map(cell => cell.textContent));

describe('a table in the viewer', () => {
  it('draws only the rows and columns in sight, and says how many there are', () => {
    const names = Array.from({ length: 300 }, (_, column) => `c${column}`);
    const row = names.map((_, column) => column).join('\t');
    render(<FileViewer name="big.tsv" text={`${names.join('\t')}\n${`${row}\n`.repeat(20_000)}`} />);
    expect(screen.getByRole('table')).toHaveAttribute('aria-rowcount', '20001');
    expect(screen.getAllByRole('row').length).toBeLessThan(200);
    expect(headers().length).toBeLessThan(40);
    expect(screen.getByText('20,000 rows, 300 columns')).toBeInTheDocument();
  });

  it('sorts by a click on a name, and the third click gives the order of the file', () => {
    render(<FileViewer name="x.csv" text={'gene,n\nB,10\nA,9\nC,\n'} />);
    const click = () => fireEvent.click(screen.getByRole('button', { name: 'n' }));
    const column = () => drawn().map(([gene]) => gene).join('');
    expect(column()).toBe('BAC');
    click();
    expect(column()).toBe('ABC');
    expect(screen.getByRole('columnheader', { name: /^n/ })).toHaveAttribute('aria-sort', 'ascending');
    // The number of a row stays that of the file.
    expect(document.querySelectorAll('.file-table-row .file-table-number')[0]).toHaveAttribute('data-number', '2');
    click();
    expect(column()).toBe('BAC');
    expect(screen.getByRole('columnheader', { name: /^n/ })).toHaveAttribute('aria-sort', 'descending');
    click();
    expect(column()).toBe('BAC');
    expect(screen.getByRole('columnheader', { name: /^n/ })).toHaveAttribute('aria-sort', 'none');
  });

  it('makes a column wider by its edge, with the pointer and with the keys', () => {
    render(<FileViewer name="x.csv" text={'gene,n\nB,10\n'} />);
    const edge = screen.getByRole('separator', { name: 'Width of gene' });
    const width = () => Number(edge.getAttribute('aria-valuenow'));
    const before = width();
    fireEvent.keyDown(edge, { key: 'ArrowRight' });
    expect(width()).toBe(before + 16);
    fireEvent(edge, new MouseEvent('pointerdown', { clientX: 100, bubbles: true }));
    fireEvent(edge, new MouseEvent('pointermove', { clientX: 150, bubbles: true }));
    fireEvent(edge, new MouseEvent('pointerup', { bubbles: true }));
    fireEvent(edge, new MouseEvent('pointermove', { clientX: 300, bubbles: true }));
    expect(width()).toBe(before + 66);
    // The click that ends a drag is on the edge, which does not sort.
    expect(screen.getByRole('columnheader', { name: /gene/ })).toHaveAttribute('aria-sort', 'none');
  });

  it('marks what a search finds and goes from hit to hit', async () => {
    render(<FileViewer name="x.csv" text={'gene,note\nTP53,a tp53 b\nMYC,x\n'} />);
    const field = screen.getByRole('searchbox');
    fireEvent.change(field, { target: { value: 'Tp5' } });
    expect(await screen.findByText('1 of 2')).toBeInTheDocument();
    expect([...document.querySelectorAll('mark')].map(mark => mark.textContent)).toEqual(['TP5', 'tp5']);
    expect(document.querySelector('mark[data-current]')?.textContent).toBe('TP5');
    fireEvent.keyDown(field, { key: 'Enter' });
    expect(document.querySelector('mark[data-current]')?.textContent).toBe('tp5');
    fireEvent.keyDown(field, { key: 'Enter' });
    expect(screen.getByText('1 of 2')).toBeInTheDocument();
    fireEvent.change(field, { target: { value: '.*' } });
    expect(await screen.findByText('No matches')).toBeInTheDocument();
  });

  it('finds a quote that the file writes twice', async () => {
    render(<FileViewer name="x.csv" text={'a,b\n"5"" pipe",1\n'} />);
    fireEvent.change(screen.getByRole('searchbox'), { target: { value: '5" p' } });
    expect(await screen.findByText('1 of 1')).toBeInTheDocument();
  });

  it('shows the lines above the header as remarks, and the raw text on demand', () => {
    render(<FileViewer name="x.tsv" text={'# made by x\na\tb\n1\t2\n'} />);
    expect(screen.getByText('1 comment line')).toBeInTheDocument();
    expect(screen.getByText('# made by x')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Raw' }));
    expect(screen.queryByRole('table')).toBeNull();
    expect([...document.querySelectorAll('.file-text-line')].map(line => line.textContent)).toEqual(['# made by x', 'a\tb', '1\t2']);
  });

  it('is markup-proof: a cell is text', () => {
    render(<FileViewer name="x.csv" text={'a,b\n<img src=x onerror=alert(1)>,2\n'} />);
    expect(drawn()).toEqual([['<img src=x onerror=alert(1)>', '2']]);
    expect(document.querySelector('img')).toBeNull();
  });
});

const jsonRows = () => [...document.querySelectorAll('.file-json-line')].map(line => line.textContent);

describe('JSON in the viewer', () => {
  it('colours by kind, folds with the number of entries, and copies the path of the chosen entry', async () => {
    const writeText = vi.fn(async () => undefined);
    vi.stubGlobal('navigator', { ...navigator, clipboard: { writeText } });
    render(<FileViewer name="x.json" text={'{"a":{"b":[1.0,"t",true,null]}}'} />);
    expect(jsonRows()).toEqual(['{1 entry', '"a": {1 entry', '"b": [4 entries', '1.0,', '"t",', 'true,', 'null', ']', '}', '}']);
    for (const [text, kind] of [['1.0', 'number'], ['"t"', 'string'], ['true', 'boolean'], ['null', 'null'], ['"b"', 'name']]) {
      expect(screen.getByText(text)).toHaveClass(`file-json-${kind}`);
    }
    fireEvent.click(screen.getByText('1.0'));
    fireEvent.click(screen.getByRole('button', { name: 'Copy path' }));
    expect(writeText).toHaveBeenLastCalledWith('$.a.b[0]');
    fireEvent.click(screen.getByRole('button', { name: 'Copy' }));
    expect(writeText).toHaveBeenLastCalledWith(formattedJson(lines('{"a":{"b":[1.0,"t",true,null]}}'), false));
    fireEvent.click(screen.getByRole('button', { name: 'Fold all' }));
    expect(jsonRows()).toEqual(['{1 entry', '"a": { "b":[1.0,"t",true,null] }1 entry', '}']);
    fireEvent.click(screen.getByRole('button', { name: 'Unfold' }));
    expect(jsonRows()).toHaveLength(5);
  });

  it('is gone through and folded with the arrow keys', () => {
    render(<FileViewer name="x.json" text={'{"a":[1,2],"b":3}'} />);
    const tree = screen.getByRole('tree');
    const press = (key: string) => fireEvent.keyDown(tree, { key });
    const path = () => document.querySelector('.file-json-path code')?.textContent;
    press('ArrowDown');
    expect(path()).toBe('$.a');
    press('ArrowLeft');
    expect(jsonRows()).toHaveLength(4);
    press('ArrowRight');
    press('ArrowRight');
    expect(path()).toBe('$.a[0]');
    press('ArrowDown');
    press('ArrowDown');
    // Past the closing bracket, which is no entry.
    expect(path()).toBe('$.b');
    press('ArrowLeft');
    expect(path()).toBe('$');
    expect(tree.getAttribute('aria-activedescendant')).toBe(screen.getAllByRole('treeitem')[0].id);
  });

  it('opens what is folded around a hit', async () => {
    render(<FileViewer name="x.json" text={'{"a":{"deep":"needle"},"b":1}'} />);
    fireEvent.click(screen.getByRole('button', { name: 'Fold all' }));
    fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'needle' } });
    expect(await screen.findByText('1 of 1')).toBeInTheDocument();
    expect(document.querySelector('mark[data-current]')?.closest('.file-json-line')?.textContent).toBe('"deep": "needle"');
  });

  it('shows a broken file as text, with the line and the reason', () => {
    render(<FileViewer name="x.json" text={'{\n  "a": 1\n  "b": 2\n}\n'} />);
    expect(screen.getByRole('alert')).toHaveTextContent('This file is not valid JSON, so it is shown as text. Line 3, character 3: a comma or a closing bracket is missing.');
    expect(document.querySelector('.file-text-line[data-fault]')?.textContent).toBe('  "b": 2');
    expect(screen.queryByRole('button', { name: 'Formatted' })).toBeNull();
  });

  it('shows the start of a file that is too large as text, and says so', () => {
    render(<FileViewer name="x.json" text={'[1,\n2,\n3'} cut />);
    expect(screen.getByText(/^This file is too large to be formatted/)).toBeInTheDocument();
    expect(document.querySelectorAll('.file-text-line')).toHaveLength(3);
  });

  it('begins a JSON Lines file with one line for each entry, and leaves out the one that breaks off', () => {
    render(<FileViewer name="x.jsonl" text={'{"a":1}\n{"a":2}\n{"a"'} cut />);
    expect(jsonRows()).toEqual(['{ "a":1 }1 entry', '{ "a":2 }1 entry']);
    expect(screen.getByText('2 entries. This is only the start of the file. Download gives the whole file.')).toBeInTheDocument();
  });

  it('draws only the lines in sight', () => {
    render(<FileViewer name="x.json" text={JSON.stringify(Array.from({ length: 50_000 }, (_, id) => ({ id })))} />);
    expect(jsonRows().length).toBeLessThan(200);
  });
});

describe('Markdown and text in the viewer', () => {
  it('shows the page, without a script and without a picture from elsewhere', () => {
    render(<FileViewer name="README.md" text={'# Title\n\n| a | b |\n|---|---|\n| 1 | <script>x()</script> |\n\n![logo](https://evil.example/p.png)\n'} />);
    expect(screen.getByRole('heading', { name: 'Title' })).toBeInTheDocument();
    expect(screen.getByRole('table')).toBeInTheDocument();
    expect(document.querySelector('script, img')).toBeNull();
    expect(screen.getByText('logo (https://evil.example/p.png)')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Raw' }));
    expect(document.querySelector('.file-text-line')?.textContent).toBe('# Title');
  });

  it('wraps lines on demand, separately for tables and texts', () => {
    render(<FileViewer name="x.csv" text={'a,b\n1,2\n'} />);
    const wrap = () => screen.getByRole('button', { name: 'Wrap lines' });
    expect(wrap()).toHaveAttribute('aria-pressed', 'false');
    fireEvent.click(wrap());
    expect(screen.getByRole('table')).toHaveAttribute('data-wrap', 'true');
    fireEvent.click(screen.getByRole('button', { name: 'Raw' }));
    fireEvent.click(wrap());
    expect(document.querySelector('.file-text')).not.toHaveAttribute('data-wrap');
  });

  it('goes to its own search with Ctrl+F, from anywhere in the window', () => {
    render(<div role="dialog"><button type="button">Close</button><FileViewer name="x.log" text="abc" /></div>);
    const close = screen.getByRole('button', { name: 'Close' });
    close.focus();
    expect(fireEvent.keyDown(close, { key: 'f', ctrlKey: true })).toBe(false);
    expect(screen.getByRole('searchbox')).toHaveFocus();
  });

  it('speaks Spanish', async () => {
    await setLanguage('es');
    render(<FileViewer name="x.csv" text={'a,b\n1,2\n'} />);
    expect(screen.getByText('1 fila, 2 columnas')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Con formato' })).toHaveAttribute('aria-pressed', 'true');
  });
});

describe('a file of the cloud', () => {
  const fetchMock = vi.fn<(url: string, init?: RequestInit) => Promise<Response>>();
  const TEAM = 'team-a';
  const upload: CloudFile = { key: `uploads/${TEAM}/id__genes.csv`, name: 'genes.csv', size: 18, updatedAt: '', source: 'upload', runId: null, url: 'https://files.example/genes?X-Amz-Signature=s' };
  const result: CloudFile = { ...upload, key: `${TEAM}/run-1/step/stats.json`, name: 'stats.json', size: 9, source: 'output', runId: 'run-1' };
  const hostedConfig = { editorMode: true, user: { id: 'u' }, team: { id: TEAM } } as CloudConfig;
  const desktopConfig = { editorMode: false, user: null, team: null, accountUrl: 'https://website.test' } as CloudConfig;

  /** Opens `file` as the Files panel does. */
  function open(file: CloudFile, config: CloudConfig) {
    const store = createStore();
    store.set(cloudConfigAtom, config);
    store.set(authUserAtom, { id: 'u', name: 'Ada', color: '#123456', kind: 'account' });
    localStorage.setItem('bionodulo.website.account', '1');
    function Opener({ children }: { children: ReactNode }) {
      const { owner } = useCloudFilesOwner();
      return <><button type="button" onClick={() => store.set(cloudPreviewSelectionAtom, { file, scope: owner })}>open</button>{children}</>;
    }
    render(<Provider store={store}><Opener><CloudWindow /></Opener></Provider>);
    fireEvent.click(screen.getByRole('button', { name: 'open' }));
    return store;
  }
  beforeEach(() => { fetchMock.mockReset(); vi.stubGlobal('fetch', fetchMock); });

  it('is read by the page itself in the hosted editor, and shown by its kind', async () => {
    fetchMock.mockImplementation(async () => new Response('gene,count\nTP53,1\n'));
    open(upload, hostedConfig);
    expect(await screen.findByRole('dialog', { name: 'Cloud file: genes.csv' })).toBeInTheDocument();
    expect(await screen.findByRole('table')).toBeInTheDocument();
    expect(drawn()).toEqual([['TP53', '1']]);
    expect(fetchMock).toHaveBeenCalledExactlyOnceWith(upload.url, expect.objectContaining({ credentials: 'omit', redirect: 'error' }));
    // The address is the right to read the file: it stands nowhere in the page.
    expect(document.body.innerHTML).not.toContain('X-Amz-Signature');
  });

  it('comes through the checked preview of the website when a run left it', async () => {
    fetchMock.mockImplementation(async () => new Response('{"a":1.0}'));
    open(result, hostedConfig);
    expect(await screen.findByText('1.0')).toHaveClass('file-json-number');
    expect(fetchMock.mock.calls.map(([url]) => url)).toEqual([expect.stringContaining(`/runs/run-1/outputs/preview?key=${encodeURIComponent(result.key)}`)]);
  });

  it.each([
    [{ ...result, name: 'report.html', key: `${TEAM}/run-1/step/report.html`, size: 3 * 1024 * 1024 }, /2 MiB preview limit/],
    [{ ...result, name: 'reads.bam', key: `${TEAM}/run-1/step/reads.bam` }, /^A result of this kind cannot be shown here/],
  ])('says without asking what the website does not show', async (file, sentence) => {
    open(file, hostedConfig);
    expect(await screen.findByRole('alert')).toHaveTextContent(sentence);
    expect(screen.getByRole('button', { name: 'Download' })).toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('says that an address has run out, without the answer of the storage', async () => {
    fetchMock.mockImplementation(async () => new Response('<Error>AccessDenied</Error>', { status: 403 }));
    open(upload, hostedConfig);
    expect(await screen.findByRole('alert')).toHaveTextContent('This file could not be read. Refresh the list in Files and try again, or download it.');
  });

  it('stops reading a file that is no text at its first bytes', async () => {
    const cancelled = vi.fn();
    fetchMock.mockImplementation(async () => new Response(new ReadableStream({
      pull(controller) { controller.enqueue(new Uint8Array([66, 65, 77, 1, 0, 0])); }, cancel: cancelled,
    })));
    open({ ...upload, name: 'reads.bam', size: 5e9 }, hostedConfig);
    expect(await screen.findByRole('alert')).toHaveTextContent('This file is no text, table or picture');
    await waitFor(() => expect(cancelled).toHaveBeenCalled());
  });

  it('closes when the team changes', async () => {
    fetchMock.mockImplementation(async () => new Response('gene,count\nTP53,1\n'));
    const store = open(upload, hostedConfig);
    await screen.findByRole('table');
    act(() => store.set(cloudConfigAtom, { ...hostedConfig, team: { id: 'team-b' } } as CloudConfig));
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(store.get(cloudPreviewSelectionAtom)).toBeNull();
  });

  it('is read by the backend in the desktop app, which the storage lets in', async () => {
    fetchMock.mockImplementation(async () => new Response('gene,count\nTP53,1\n', { status: 206, headers: { 'Content-Range': `bytes 0-17/${FILE_START_BYTES * 2}` } }));
    open(upload, desktopConfig);
    expect(await screen.findByText('1 row, 2 columns. This is only the start of the file. Download gives the whole file.')).toBeInTheDocument();
    const [url, init] = fetchMock.mock.lastCall!;
    expect(url).toBe('/api/workspace/cloud-read');
    expect(JSON.parse(init!.body as string)).toEqual({ url: upload.url });
  });
});

/** As ModalHost mounts it. */
function CloudWindow() {
  return <CloudOutputPreviewModal />;
}
