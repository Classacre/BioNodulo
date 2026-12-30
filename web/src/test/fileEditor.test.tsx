// The editor of text files: that only the changed place of a file changes, and
// that nothing a person changed is lost without a question.
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Provider, createStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { CloudFile } from '@bionodulo/contract';
import CloudOutputPreviewModal from '../components/modals/CloudOutputPreviewModal';
import HtmlPreviewModal from '../components/modals/HtmlPreviewModal';
import { startOf } from '../components/modals/fileStart';
import ConfirmDialogHost from '../components/ui/ConfirmDialogHost';
import { useCloudFilesOwner } from '../features/cloudRuns/cloudFilesOwner';
import { copyName, EDITABLE_ENDINGS, MAX_EDITED_BYTES } from '../features/fileEditor/editable';
import { change, changeInFile, indented, inField, redo, undo, type Edits } from '../features/fileEditor/edits';
import { bytesOf, openText } from '../features/fileEditor/encoding';
import { onFileSaved } from '../features/fileEditor/savedFiles';
import { addRow, deleteRow, setCell, type TableEdit } from '../features/fileEditor/tableEdits';
import { UNSAVED_FILE_MARK } from '../features/fileEditor/unsaved';
import { cellsOf, readTable } from '../features/fileViewer/table';
import { setLanguage } from '../i18n';
import { authUserAtom, cloudConfigAtom, type CloudConfig } from '../state/appAtoms';
import { cloudPreviewSelectionAtom } from '../state/cloudPreview';
import { getDialogSnapshot, resolveDialog } from '../state/dialogs';
import type { HtmlPreviewState } from '../state/lightboxAtoms';

const upload = vi.hoisted(() => vi.fn());
vi.mock('../api/cloudFiles', async original => ({ ...await original<object>(), uploadBrowserFileToCloud: upload }));

type Bytes = Uint8Array<ArrayBuffer>;
const utf8 = (text: string): Bytes => new TextEncoder().encode(text);
const latin = (text: string): Bytes => Uint8Array.from(text, letter => letter.charCodeAt(0));
const utf16 = (text: string): Bytes => { const bytes = bytesOf({ text, charset: 'utf-16le', mark: true }); return bytes as Bytes; };
const asText = (bytes: Uint8Array) => Array.from(bytes, byte => String.fromCharCode(byte)).join('');

beforeEach(async () => { await setLanguage('en'); upload.mockReset(); });
afterEach(() => {
  cleanup();
  getDialogSnapshot().forEach(dialog => resolveDialog(dialog.id, null));
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('which files', () => {
  it('are edited here is what the engine writes', () => {
    const shared = JSON.parse(readFileSync(resolve(__dirname, '../../../tests/fixtures/editable_files.json'), 'utf8')) as { endings: string[]; maxBytes: number };
    expect([...EDITABLE_ENDINGS].sort()).toEqual(shared.endings);
    expect(MAX_EDITED_BYTES).toBe(shared.maxBytes);
  });

  it('is said by the mark that the desktop shell looks for', () => {
    expect(readFileSync(resolve(__dirname, '../../../desktop/src-tauri/src/main_window.rs'), 'utf8')).toContain(`hasAttribute('${UNSAVED_FILE_MARK}')`);
  });

  it('get a name for a copy that says what it is', () => {
    expect(['genes.csv', 'a.b.tsv', 'x-edited.csv', 'x-edited-2.csv'].map(copyName)).toEqual(['genes-edited.csv', 'a.b-edited.tsv', 'x-edited.csv', 'x-edited-2.csv']);
  });

  it('a file that was read only in part, or is too large, comes without its bytes', () => {
    expect(startOf({ bytes: utf8('a,b\n'), cut: true })).toEqual({ kind: 'text', text: 'a,b\n', cut: true });
    expect(startOf({ bytes: new Uint8Array(MAX_EDITED_BYTES + 1).fill(65), cut: false })).not.toHaveProperty('bytes');
    expect(startOf({ bytes: utf8('a,b\n'), cut: false })).toHaveProperty('bytes');
  });
});

describe('the encoding of a file', () => {
  const every = Uint8Array.from({ length: 256 }, (_, at) => at).filter(byte => byte > 31 || (byte > 8 && byte < 14));
  it.each([
    ['UTF-8', utf8('é,β,😀\r\n')], ['UTF-8 with a mark', utf8('\uFEFFé\r\n')], ['UTF-16', utf16('é,β,😀\r\n')], ['every letter of windows-1252', every],
  ])('stays: %s', (_what, bytes) => {
    const open = openText(bytes)!;
    expect(open.text.startsWith('\uFEFF')).toBe(false);
    expect(asText(bytesOf(open) as Bytes)).toBe(asText(bytes));
  });

  it('names a letter it does not know, and gives up a file that it could not write back', () => {
    expect(bytesOf({ text: 'aé β', charset: 'windows-1252', mark: false })).toEqual({ missing: 'β' });
    expect(bytesOf({ text: '😀', charset: 'windows-1252', mark: false })).toEqual({ missing: '😀' });
    // Half of a letter, and half of a pair of bytes.
    expect(openText(Uint8Array.of(0xff, 0xfe, 0x00, 0xd8, 0x41, 0x00))).toBeNull();
    expect(openText(Uint8Array.of(0xff, 0xfe, 0x41))).toBeNull();
  });
});

describe('the edits of a text', () => {
  const type = (edits: Edits, from: string, to: string, at: number) => change(edits, changeInFile(edits.text, inField(edits.text), inField(edits.text).replace(from, to))!, at);

  it('keep every line end that was not touched, and give a new line the one its neighbours have', () => {
    const edit = (text: string, from: string, to: string) => { const edits = { text, past: [], future: [] }; return type(edits, from, to, 0).text; };
    expect(edit('a\r\nb\r\nc\n', 'b', 'x\ny')).toBe('a\r\nx\r\ny\r\nc\n');
    expect(edit('a\nb\r\nc', 'c', 'c\nd')).toBe('a\nb\r\nc\r\nd');
    expect(edit('a\r\nb\r\n', 'a\nb', 'ab')).toBe('ab\r\n');
    expect(edit('a\rb\r', 'b', 'b\nc')).toBe('a\rb\rc\r');
    expect(edit('ab', 'a', 'a\n')).toBe('a\nb');
  });

  it('are taken back and done again, what was typed in one go together', () => {
    let edits: Edits = { text: 'a\r\n', past: [], future: [] };
    edits = type(edits, 'a', 'ab', 0);
    edits = type(edits, 'ab', 'abc', 500);
    edits = type(edits, 'abc', 'abcd', 5000);
    expect(edits.past).toHaveLength(2);
    expect(undo(edits).text).toBe('abc\r\n');
    expect(undo(undo(edits)).text).toBe('a\r\n');
    expect(redo(redo(undo(undo(edits)))).text).toBe('abcd\r\n');
    expect(undo(undo(undo(edits)))).toMatchObject({ text: 'a\r\n', past: [] });
    let gone: Edits = { text: 'word', past: [], future: [] };
    gone = type(type(gone, 'word', 'wor', 0), 'wor', 'wo', 10);
    expect([gone.text, undo(gone).text]).toEqual(['wo', 'word']);
  });

  it('indent the chosen lines, and take back no more than there is', () => {
    expect(indented({ value: 'ab', start: 1, end: 1 }, '  ', false)).toEqual({ value: 'a  b', start: 3, end: 3 });
    const all = indented({ value: 'a\n\nb\nc', start: 0, end: 5 }, '  ', false);
    expect(all).toEqual({ value: '  a\n\n  b\nc', start: 2, end: 9 });
    expect(indented({ value: '    a\n b\nc', start: 0, end: 10 }, '  ', true).value).toBe('  a\nb\nc');
    expect(indented({ value: '\ta', start: 2, end: 2 }, '\t', true)).toEqual({ value: 'a', start: 1, end: 1 });
  });
});

describe('the edits of a table', () => {
  const done = (edit: TableEdit | null) => { if (!edit || 'refused' in edit) throw new Error(JSON.stringify(edit)); return edit.table.text; };
  const MESSY = '# made by hand\r\nname;"note";n\r\n"Smith; J";"said ""hi""";1\r\n5" pipe; a ;2\r\n\r\n"two\r\nlines";;3';

  it('change one cell and no other letter of the file', () => {
    const table = readTable(MESSY, 'x.csv');
    expect(done(setCell(table, 'x.csv', 1, 2, '22'))).toBe(MESSY.replace(' a ;2', ' a ;22'));
    // A cell in quotes keeps them; one that needs quotes gets them.
    expect(done(setCell(table, 'x.csv', 0, 1, 'x'))).toBe(MESSY.replace('"said ""hi"""', '"x"'));
    expect(done(setCell(table, 'x.csv', 1, 1, 'b;c'))).toBe(MESSY.replace(' a ;', '"b;c";'));
    expect(done(setCell(table, 'x.csv', 1, 1, 'say "x"'))).toBe(MESSY.replace(' a ;', '"say ""x""";'));
    expect(done(setCell(table, 'x.csv', 1, 0, '#5'))).toBe(MESSY.replace('5" pipe', '"#5"'));
    expect(done(setCell(table, 'x.csv', 2, 2, ''))).toBe(MESSY.slice(0, -1));
    expect(setCell(table, 'x.csv', 1, 2, '2')).toBeNull();
  });

  it('fill up a row that is shorter than the table', () => {
    expect(done(setCell(readTable('a,b,c\n1\n2,3,4\n'), '', 0, 2, 'x'))).toBe('a,b,c\n1,,x\n2,3,4\n');
  });

  it('add and delete a row with the line end of the file, and leave a missing last one missing', () => {
    const csv = readTable('a,b\r\n1,2\r\n3,4');
    expect(done(addRow(csv, '', 0))).toBe('a,b\r\n1,2\r\n,\r\n3,4');
    expect(done(addRow(csv, '', 1))).toBe('a,b\r\n1,2\r\n3,4\r\n,');
    expect(done(deleteRow(csv, '', 1))).toBe('a,b\r\n1,2');
    expect(done(deleteRow(csv, '', 0))).toBe('a,b\r\n3,4');
    expect(done(addRow(readTable('a,b\n'), '', null))).toBe('a,b\n,\n');
    expect(done(addRow(readTable('a,b'), '', null))).toBe('a,b\n,');
    expect(done(deleteRow(readTable('a,b\n1,2\n'), '', 0))).toBe('a,b\n');
    const names = readTable('name\nx\ny\n');
    expect(done(addRow(names, '', 0))).toBe('name\nx\n""\ny\n');
    expect(done(setCell(names, '', 0, 0, ''))).toBe('name\n""\ny\n');
    expect(done(addRow(readTable('chr1\t1\t2\n', 'x.bed'), 'x.bed', 0))).toBe('chr1\t1\t2\n\t\t\n');
  });

  it('keep the delimiter when an edit would let another one look likelier', () => {
    const table = readTable('a,b\n1,2\n');
    const edited = setCell(table, '', 0, 1, 'x;y;z') as { table: typeof table };
    expect(edited.table.delimiter).toBe(',');
    expect(cellsOf(edited.table, 0)).toEqual(['1', 'x;y;z']);
  });

  it('are refused when the format cannot hold the value, or when other rows would change with it', () => {
    const calls = readTable('#CHROM\tPOS\nchr1\t5\nchr2\t6\n', 'x.vcf');
    expect(setCell(calls, 'x.vcf', 0, 1, 'a\tb')).toEqual({ refused: 'value' });
    expect(setCell(calls, 'x.vcf', 0, 1, 'a\nb')).toEqual({ refused: 'value' });
    expect(done(setCell(calls, 'x.vcf', 0, 1, 'a"b'))).toContain('chr1\ta"b\n');
    expect(setCell(calls, 'x.vcf', 0, 0, '#chr1')).toEqual({ refused: 'rows' });
    // The quote that nothing closes would close behind the new one and take the rows between with it.
    const open = readTable('a,b\n"x,1\ny,2\nz,3\n');
    expect(setCell(open, '', 2, 0, ',z')).toEqual({ refused: 'rows' });
    expect(deleteRow(readTable('a,b\n"x,1\n"a"b,2\nz",3\n'), '', 1)).toEqual({ refused: 'rows' });
  });

  it('change only their own row in every table that is read here', () => {
    for (const text of ['a\tb\tc\n1\t2\t3\n4\t5\t6\n', '\uFEFFa,b\r\n"1","2"\r\n3,4\r\n', 's1\ts2\nTP53\t1\t2\nMYC\t3\t4\n', 'a|b\r1|2\r3|4\r']) {
      const table = readTable(text);
      for (let row = 0; row < table.rows; row += 1) {
        for (let column = 0; column < table.columns; column += 1) {
          const edited = done(setCell(table, '', row, column, 'NEW'));
          expect(edited.slice(0, table.starts[row])).toBe(text.slice(0, table.starts[row]));
          expect(edited.endsWith(text.slice(table.ends[row]))).toBe(true);
        }
      }
    }
  });
});

// ---------------------------------------------------------------- the windows

/** The editor comes with the first Edit, which takes its time on a busy machine. */
const LOADING = { timeout: 10_000 };

/** A workspace with one file, behind the two routes the window uses. */
function workspace(content: Bytes) {
  const disk = { now: content as Bytes | null, copies: [] as { path: string; text: string }[], refuse: null as { status: number; detail: string } | null, saves: 0 };
  vi.stubGlobal('fetch', vi.fn(async (_input: RequestInfo | URL, init?: RequestInit) => {
    if (init?.method !== 'PUT') return disk.now ? new Response(disk.now) : new Response(null, { status: 404 });
    const form = init.body as FormData;
    const path = String(form.get('path'));
    const bytes = new Uint8Array(await (form.get('file') as File).arrayBuffer());
    const opened = form.get('opened') as File | null;
    const refused = (status: number, detail: string) => new Response(JSON.stringify({ detail }), { status, headers: { 'Content-Type': 'application/json' } });
    if (disk.refuse) return refused(disk.refuse.status, disk.refuse.detail);
    if (opened) {
      if (!disk.now) return refused(404, 'gone');
      if (asText(new Uint8Array(await opened.arrayBuffer())) !== asText(disk.now)) return refused(409, 'changed');
      disk.now = bytes;
      disk.saves += 1;
    } else disk.copies.push({ path, text: asText(bytes) });
    return new Response(JSON.stringify({ path, size: bytes.length }), { headers: { 'Content-Type': 'application/json' } });
  }));
  return disk;
}

const FILE: HtmlPreviewState = { src: '/api/workspace/download?path=data%2Fa.csv', filename: 'a.csv', path: 'data/a.csv', own: { saving: 'here' } };
const named = (filename: string): HtmlPreviewState => ({ ...FILE, filename, path: `data/${filename}`, src: `/api/workspace/download?path=data%2F${filename}` });

async function openWindow(state: HtmlPreviewState = FILE, config: Partial<CloudConfig> | null = null) {
  const store = createStore();
  if (config) store.set(cloudConfigAtom, config as CloudConfig);
  const onClose = vi.fn();
  render(<Provider store={store}><HtmlPreviewModal {...state} onClose={onClose} /><ConfirmDialogHost /></Provider>);
  await waitFor(() => expect(document.querySelector('.file-viewer')).not.toBeNull(), LOADING);
  return { onClose, user: userEvent.setup() };
}
const press = (name: string | RegExp) => fireEvent.click(screen.getByRole('button', { name }));
async function edit() {
  press('Edit');
  await waitFor(() => expect(document.querySelector('.file-editor')).not.toBeNull(), LOADING);
}
const cell = (text: string) => screen.getAllByRole('gridcell').find(one => one.textContent === text)!;
async function writeInCell(user: ReturnType<typeof userEvent.setup>, from: string, to: string) {
  fireEvent.mouseDown(cell(from));
  fireEvent.doubleClick(cell(from));
  const field = within(screen.getByRole('grid')).getByRole('textbox');
  await user.clear(field);
  await user.type(field, to);
}
const question = () => screen.findByRole('dialog', { name: /\?$|meanwhile|gone|not saved|not valid/ });

describe('the window with a file of the workspace', () => {
  it.each([
    ['a byte order mark and CRLF', utf8('\uFEFFname,n\r\n"é, x",1\r\nb,2'), utf8('\uFEFFname,n\r\n"é, x",1\r\nb,77')],
    ['UTF-16', utf16('name\tn\r\né\t1\r\nb\t2\r\n'), utf16('name\tn\r\né\t1\r\nb\t77\r\n')],
    ['windows-1252', latin('name;n\r\n\xe9;1\r\nb;2\r\n'), latin('name;n\r\n\xe9;1\r\nb;77\r\n')],
  ])('saves one changed cell of a table with %s and nothing else', async (_what, before, after) => {
    const disk = workspace(before);
    const { user } = await openWindow();
    // The browser's store answers a part of a file with what it holds of an older one.
    expect(vi.mocked(fetch).mock.calls[0][1]).toMatchObject({ cache: 'no-store' });
    await edit();
    await writeInCell(user, '2', '77{Enter}');
    press('Save');
    await waitFor(() => expect(disk.saves).toBe(1));
    expect(asText(disk.now!)).toBe(asText(after));
    await waitFor(() => expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled());
    press('Done');
    expect(await screen.findByRole('cell', { name: '77' })).toBeInTheDocument();
  });

  it('is moved in with the keys of a spreadsheet', async () => {
    const disk = workspace(utf8('a,b\n1,2\n3,4\n'));
    const { user } = await openWindow();
    await edit();
    await waitFor(() => expect(screen.getByRole('grid')).toHaveFocus());
    await user.keyboard('{ArrowRight}{ArrowRight}x{Tab}');
    await user.keyboard('{ArrowDown}{Enter}{Backspace}5{Alt>}{Enter}{/Alt}6{Enter}');
    await user.keyboard('{ArrowUp}{Delete}{Control>}s{/Control}');
    await waitFor(() => expect(disk.saves).toBe(1));
    expect(asText(disk.now!)).toBe('a,b\n1,\n3,"5\n6"\n');
    await user.keyboard('{Control>}z{/Control}');
    expect(cell('x')).toBeDefined();
    await user.keyboard('{Control>}{Shift>}z{/Shift}{/Control}');
    expect(cell('x')).toBeUndefined();
  });

  it('leaves a cell as it was after Escape, and only then asks to close', async () => {
    workspace(utf8('a,b\n1,2\n'));
    const { user, onClose } = await openWindow();
    await edit();
    await writeInCell(user, '2', 'x');
    await user.keyboard('{Escape}');
    expect(cell('2')).toBeDefined();
    expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled();
    await user.keyboard('{Escape}');
    expect(onClose).toHaveBeenCalledOnce();
  });

  it('adds and deletes rows, and says why a value does not fit', async () => {
    const disk = workspace(utf8('#CHROM\tPOS\nchr1\t5\nchr2\t6\n'));
    const { user } = await openWindow(named('x.vcf'));
    await edit();
    expect(screen.getByRole('button', { name: 'Delete row' })).toBeDisabled();
    fireEvent.mouseDown(cell('chr1'));
    press('Delete row');
    press('Add row');
    await user.keyboard('chr9{Tab}7');
    fireEvent.change(within(screen.getByRole('grid')).getByRole('textbox'), { target: { value: '7\t8' } });
    press('Save');
    expect(await screen.findByRole('alert')).toHaveTextContent('cannot hold a tab');
    expect(disk.saves).toBe(0);
    fireEvent.change(within(screen.getByRole('grid')).getByRole('textbox'), { target: { value: '7' } });
    press('Save');
    await waitFor(() => expect(disk.saves).toBe(1));
    expect(asText(disk.now!)).toBe('#CHROM\tPOS\nchr2\t6\nchr9\t7\n');
  });

  it('keeps the digits of a number and asks before it saves broken JSON', async () => {
    const disk = workspace(utf8('{"id": 12345678901234567890,\r\n "n": 1}\r\n'));
    await openWindow(named('a.json'));
    await edit();
    const field = screen.getByRole('textbox', { name: 'a.json' });
    fireEvent.change(field, { target: { value: '{"id": 12345678901234567890,\n "n": }\n' } });
    press('Save');
    const asked = await question();
    expect(asked).toHaveTextContent('Line 2, character 7');
    fireEvent.click(within(asked).getByRole('button', { name: 'Keep editing' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Line 2, character 7');
    // The caret follows the message, a moment later on a busy computer.
    await waitFor(() => expect((field as HTMLTextAreaElement).selectionStart).toBe(35));
    expect(disk.saves).toBe(0);
    press('Save');
    fireEvent.click(within(await question()).getByRole('button', { name: 'Save anyway' }));
    await waitFor(() => expect(disk.saves).toBe(1));
    fireEvent.change(field, { target: { value: '{"id": 12345678901234567890,\n "n": 2}\n' } });
    press('Save');
    await waitFor(() => expect(disk.saves).toBe(2));
    expect(asText(disk.now!)).toBe('{"id": 12345678901234567890,\r\n "n": 2}\r\n');
  });

  it('takes a typed text back and does it again, and Tab indents', async () => {
    workspace(utf8('one\ntwo\n'));
    const { user } = await openWindow(named('a.md'));
    await edit();
    const field = screen.getByRole<HTMLTextAreaElement>('textbox', { name: 'a.md' });
    expect(field).toHaveFocus();
    await user.keyboard('# {Tab}');
    expect(field.value).toBe('#   one\ntwo\n');
    expect(await within(screen.getByRole('region', { name: 'Page of a.md' })).findByRole('heading', { name: 'one' })).toBeInTheDocument();
    press('Undo');
    expect(field.value).toBe('one\ntwo\n');
    press('Redo');
    expect(field.value).toBe('#   one\ntwo\n');
  });

  it('offers UTF-8 for a letter the old encoding does not have', async () => {
    const disk = workspace(latin('caf\xe9\r\n'));
    await openWindow(named('a.txt'));
    await edit();
    fireEvent.change(screen.getByRole('textbox', { name: 'a.txt' }), { target: { value: 'café β\n' } });
    press('Save');
    const asked = await question();
    expect(asked).toHaveTextContent('β');
    fireEvent.click(within(asked).getByRole('button', { name: 'Save as UTF-8' }));
    await waitFor(() => expect(disk.saves).toBe(1));
    expect(asText(disk.now!)).toBe(asText(utf8('café β\r\n')));
  });

  const changedOutside = async (now = 'a,b\n1,9\n') => {
    const disk = workspace(utf8('a,b\n1,2\n'));
    const opened = await openWindow();
    await edit();
    await writeInCell(opened.user, '2', '3{Enter}');
    disk.now = utf8(now);
    press('Save');
    return { ...opened, disk, asked: await question() };
  };
  it('overwrites a file that changed meanwhile only when it is told to', async () => {
    const { disk, asked } = await changedOutside();
    expect(asText(disk.now!)).toBe('a,b\n1,9\n');
    fireEvent.click(within(asked).getByRole('button', { name: 'Overwrite' }));
    await waitFor(() => expect(asText(disk.now!)).toBe('a,b\n1,3\n'));
  });
  it('takes the new version of such a file, which can be another table', async () => {
    const { disk, asked } = await changedOutside('a;b;c;d\n1;2;9;4\n5;6;7;8\n');
    fireEvent.click(within(asked).getByRole('button', { name: 'Take the new version' }));
    await waitFor(() => expect(cell('9')).toBeDefined());
    expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled();
    expect(disk.saves).toBe(0);
  });
  it('saves a copy beside such a file and then shows the new version', async () => {
    const { disk, asked } = await changedOutside();
    fireEvent.click(within(asked).getByRole('button', { name: 'Save a copy' }));
    expect(await screen.findByText(/Saved as data\/a-edited\.csv/)).toBeInTheDocument();
    expect(disk.copies).toEqual([{ path: 'data/a-edited.csv', text: 'a,b\n1,3\n' }]);
    expect(asText(disk.now!)).toBe('a,b\n1,9\n');
    expect(screen.getByRole('cell', { name: '9' })).toBeInTheDocument();
  });
  it('goes on editing after Escape in that question', async () => {
    const { disk, user, asked } = await changedOutside();
    await user.keyboard('{Escape}');
    await waitFor(() => expect(asked).not.toBeInTheDocument());
    expect(cell('3')).toBeDefined();
    expect(disk.saves).toBe(0);
  });

  it('makes a file that is gone again, and offers a copy when the file cannot be written', async () => {
    const disk = workspace(utf8('a,b\n1,2\n'));
    const { user } = await openWindow();
    await edit();
    await writeInCell(user, '2', '3{Enter}');
    disk.refuse = { status: 403, detail: 'It may be open in another program' };
    press('Save');
    const failed = await question();
    expect(failed).toHaveTextContent('open in another program');
    fireEvent.click(within(failed).getByRole('button', { name: 'Keep editing' }));
    await waitFor(() => expect(failed).not.toBeInTheDocument());
    Object.assign(disk, { refuse: null, now: null });
    press('Save');
    fireEvent.click(within(await question()).getByRole('button', { name: 'Save it again' }));
    await waitFor(() => expect(disk.copies).toEqual([{ path: 'data/a.csv', text: 'a,b\n1,3\n' }]));
    await waitFor(() => expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled());
  });
});

describe('changes that are not saved', () => {
  const changed = async () => {
    const disk = workspace(utf8('a,b\n1,2\n'));
    const opened = await openWindow();
    await edit();
    // Still in the open cell: this counts too.
    await writeInCell(opened.user, '2', '3');
    return { ...opened, disk };
  };
  const ways: [string, () => void][] = [
    ['the button of the window', () => press(/Close/)],
    ['the ground behind the window', () => fireEvent.click(document.querySelector('.fullscreen-overlay')!)],
    ['Escape', () => { act(() => screen.getByRole('button', { name: 'Undo' }).focus()); fireEvent.keyDown(document.activeElement!, { key: 'Escape' }); }],
    ['Cancel', () => press('Cancel')],
  ];
  it.each(ways)('are asked about before they are lost by %s', async (_way, leave) => {
    const { onClose, disk } = await changed();
    leave();
    const asked = await question();
    expect(onClose).not.toHaveBeenCalled();
    fireEvent.click(within(asked).getByRole('button', { name: 'Keep editing' }));
    await waitFor(() => expect(asked).not.toBeInTheDocument());
    expect(onClose).not.toHaveBeenCalled();
    expect(cell('3')).toBeDefined();
    expect(disk.saves).toBe(0);
  });

  it('are saved, or dropped, on the way out', async () => {
    const { onClose, disk } = await changed();
    press(/Close/);
    fireEvent.click(within(await question()).getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(onClose).toHaveBeenCalledOnce());
    expect(asText(disk.now!)).toBe('a,b\n1,3\n');
    cleanup();
    const second = await changed();
    press(/Close/);
    fireEvent.click(within(await question()).getByRole('button', { name: 'Discard changes' }));
    await waitFor(() => expect(second.onClose).toHaveBeenCalledOnce());
    expect(second.disk.saves).toBe(0);
  });

  it('do not let the window close when saving them fails', async () => {
    const { onClose, disk } = await changed();
    disk.refuse = { status: 500, detail: 'No space left' };
    press(/Close/);
    fireEvent.click(within(await question()).getByRole('button', { name: 'Save' }));
    fireEvent.click(within(await screen.findByRole('dialog', { name: 'The file was not saved' })).getByRole('button', { name: 'Keep editing' }));
    await waitFor(() => expect(screen.queryByRole('dialog', { name: 'The file was not saved' })).toBeNull());
    expect(onClose).not.toHaveBeenCalled();
    expect(cell('3')).toBeDefined();
  });

  it('hold the page and tell the desktop shell, until they are saved', async () => {
    const { disk } = await changed();
    const leaves = () => window.dispatchEvent(new Event('beforeunload', { cancelable: true }));
    expect(document.documentElement).toHaveAttribute(UNSAVED_FILE_MARK);
    expect(leaves()).toBe(false);
    press('Save');
    await waitFor(() => expect(disk.saves).toBe(1));
    await waitFor(() => expect(document.documentElement).not.toHaveAttribute(UNSAVED_FILE_MARK));
    expect(leaves()).toBe(true);
  });
});

describe('a file that stays as it is', () => {
  const RESULT: HtmlPreviewState = { src: '/api/previews/r1/n?path=counts.csv', filename: 'counts.csv', path: 'D:\\ws\\runs\\r1\\n\\counts.csv' };

  it.each([['a result of a run', RESULT], ['a file in the folder of a run', { ...FILE, filename: 'counts.csv', path: 'runs/r1/n/counts.csv', own: { saving: 'copy' as const } }]])(
    'is copied into the workspace: %s', async (_what, state) => {
      const disk = workspace(utf8('a,b\n1,2\n'));
      const saved = vi.fn();
      const stop = onFileSaved(saved);
      const { user } = await openWindow(state);
      await edit();
      expect(screen.getByText(/the files of a run stay as they are/)).toBeInTheDocument();
      expect(screen.queryByRole('button', { name: 'Save' })).toBeNull();
      await writeInCell(user, '2', '3{Enter}');
      press('Save a copy');
      expect(await screen.findByText(/Saved as uploads\/counts-edited\.csv/)).toBeInTheDocument();
      stop();
      expect(disk.copies).toEqual([{ path: 'uploads/counts-edited.csv', text: 'a,b\n1,3\n' }]);
      expect(disk.saves).toBe(0);
      expect(saved).toHaveBeenCalledWith('workspace');
      expect(screen.getByRole('cell', { name: '2' })).toBeInTheDocument();
    });

  it.each<[string, HtmlPreviewState, Partial<CloudConfig> | null]>([
    ['a guest of a shared session', RESULT, { tunnelGuest: true }],
    ['the hosted editor', RESULT, { editorMode: true }],
    ['a folder the engine does not write to', { ...FILE, own: {} }, null],
    ['a kind of file that is not edited', named('a.sam'), null],
  ])('has no Edit: %s', async (_what, state, config) => {
    workspace(utf8('a,b\n1,2\n'));
    await openWindow(state, config);
    expect(screen.queryByRole('button', { name: 'Edit' })).toBeNull();
  });

  it('has an Edit that says why it does nothing when the file is too large', async () => {
    workspace(new Uint8Array(MAX_EDITED_BYTES + 1).fill(65));
    await openWindow(named('a.txt'));
    expect(screen.getByRole('button', { name: 'Edit' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Edit' })).toHaveAttribute('title', expect.stringContaining('5 MB'));
  });

  const CLOUD = { key: 'uploads/t/1__a.csv', name: 'a.csv', size: 8, source: 'upload', runId: null, url: 'https://files.example/a.csv', updatedAt: '' } as unknown as CloudFile;
  function OpensCloudFile({ store }: { store: ReturnType<typeof createStore> }) {
    const { owner } = useCloudFilesOwner();
    return <button type="button" onClick={() => store.set(cloudPreviewSelectionAtom, { file: CLOUD, scope: owner })}>open</button>;
  }
  it('is copied to the uploads of the team in the cloud, by the way of any upload', async () => {
    const store = createStore();
    store.set(cloudConfigAtom, { editorMode: true, user: { id: 'u' }, team: { id: 't' } } as CloudConfig);
    store.set(authUserAtom, { id: 'u' } as never);
    const read = vi.fn(async () => new Response(utf8('a,b\n1,2\n')));
    vi.stubGlobal('fetch', read);
    upload.mockResolvedValue('uploads/t/2__a-edited.csv');
    render(<Provider store={store}><OpensCloudFile store={store} /><CloudOutputPreviewModal /><ConfirmDialogHost /></Provider>);
    press('open');
    await screen.findByRole('table');
    await edit();
    expect(screen.getByText(/Files in the cloud stay as they are/)).toBeInTheDocument();
    const user = userEvent.setup();
    await writeInCell(user, '2', '3{Enter}');
    fireEvent.click(screen.getByRole('button', { name: 'Close cloud preview' }));
    fireEvent.click(within(await question()).getByRole('button', { name: 'Keep editing' }));
    upload.mockRejectedValueOnce(new TypeError('Failed to fetch'));
    press('Save a copy');
    const failed = await question();
    fireEvent.click(within(failed).getByRole('button', { name: 'OK' }));
    await waitFor(() => expect(failed).not.toBeInTheDocument());
    press('Save a copy');
    expect(await screen.findByText(/Saved as a-edited\.csv in the cloud files/)).toBeInTheDocument();
    const file = upload.mock.calls[1][0] as File;
    expect([file.name, await file.text()]).toEqual(['a-edited.csv', 'a,b\n1,3\n']);
    expect(read).toHaveBeenCalledOnce();
  });
});
