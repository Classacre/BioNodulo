// A file from the desktop over the editor: the canvas takes it, the rest of the
// window refuses it, and nothing leaves either to the browser, which would open
// the file itself. jsdom has no drag events, so they are made from plain ones.
import { act, cleanup, render, renderHook, screen, waitFor } from '@testing-library/react';
import { createPortal } from 'react-dom';
import { getDefaultStore, useAtomValue } from 'jotai';
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import ParamControl from '../components/canvas/ParamControl';
import { WORKSPACE_FILE_DRAG } from '../components/canvas/FileParamControl';
import WorkflowTabs from '../components/layout/WorkflowTabs';
import ConfirmDialogHost from '../components/ui/ConfirmDialogHost';
import { DoiUploadOverlay } from '../doi/DoiUploadOverlay';
import { onFileDrag } from '../features/canvasInput/fileDrop';
import { guardFileDrops } from '../features/canvasInput/fileDropGuard';
import { NODE_DRAG_TYPE } from '../features/canvasInput/nodeDrag';
import { canvasDragOver, createWorkspaceFileDrop } from '../features/canvasInput/workspaceFileDrop';
import { activeModalAtom, closeModal } from '../features/modals/modalRegistry';
import { runContentKey, useQueuePause } from '../features/runs/foreignContent';
import { SAVED } from '../features/workflow/saveState';
import { queueModeAtom, useQueueMode } from '../hooks/workflow/useQueueMode';
import { useWorkflow } from '../hooks/workflow/useWorkflow';
import { setLanguage } from '../i18n';
import { collabRoom, collabRoomIdAtom, type CollabRoomSync } from '../state/collabSession';
import { getDialogSnapshot, resolveDialog } from '../state/dialogs';
import { dismissAllNotifications, getNotificationsSnapshot, toast } from '../state/notifications';
import { openWorkflowAtom, usePublishOpenTab } from '../state/openTab';
import type { ObjectInfo, Workflow } from '../types';
import { installTestCommands, type TestCommands } from './helpers/commands';
import { jsonFile, plainPng, pngFile, workflowNamed } from './helpers/workflowFiles';

const logged = vi.hoisted(() => ({ logError: vi.fn() }));
vi.mock('../state/logging', () => logged);
vi.mock('../api/client', async importOriginal => ({ ...(await importOriginal<typeof import('../api/client')>()), apiGetText: vi.fn() }));

const store = getDefaultStore();
const FILES = ['Files'];

interface DragParts { types?: readonly string[]; files?: File[]; relatedTarget?: EventTarget | null; data?: Record<string, string> }

function drag(type: string, target: EventTarget, { types = FILES, files = [], relatedTarget = null, data = {} }: DragParts = {}) {
  const event = new Event(type, { bubbles: true, cancelable: true }) as DragEvent;
  const dataTransfer = { types, files, dropEffect: 'move', getData: (kind: string) => data[kind] ?? '' };
  Object.defineProperties(event, { dataTransfer: { value: dataTransfer }, relatedTarget: { value: relatedTarget } });
  act(() => { target.dispatchEvent(event); });
  return { event, dataTransfer };
}

/** The drag of a file up to its drop. */
function dropOn(target: EventTarget, ...files: File[]) {
  drag('dragenter', target);
  drag('dragover', target);
  return drag('drop', target, { files });
}

const messages = () => getNotificationsSnapshot().map(({ tone, title, message }) => ({ tone, title, message }));
const isDragging = () => document.documentElement.hasAttribute('data-file-drag');

let commands: TestCommands;
let importWorkflow: ReturnType<typeof vi.fn<(workflow: Workflow) => boolean>>;
let removeGuard: () => void;
let page: HTMLElement;
const at = (selector: string) => page.querySelector<HTMLElement>(selector)!;
const frame = () => at('.main-canvas').getAttribute('data-file-drop');

const open = (workflow: Workflow, id: string) => store.set(openWorkflowAtom, { ...workflow, id });

/** What the open room says of this person: an editor of the session, or somebody who may only view it. */
const roomFor = (viewer: boolean) => ({ canWrite: () => !viewer, viewerOfSession: () => viewer }) as unknown as CollabRoomSync;

/** The open tab is bound to a room this person may, or may not, write to. */
function share(workflow: Workflow, viewer = false) {
  open(workflow, 'shared');
  store.set(collabRoomIdAtom, 'shared');
  collabRoom.current = roomFor(viewer);
}

beforeAll(async () => { await import('../features/canvasInput/workspaceFileNodes'); });

beforeEach(async () => {
  await setLanguage('en');
  page = document.createElement('div');
  page.innerHTML = '<div class="topbar"><button>Run</button></div><div class="main-canvas"><p class="inside">canvas</p></div><input type="file"><input class="text">';
  document.body.append(page);
  let opened = 0;
  // An import shows its workflow: in a tab of its own, or in the shared one.
  importWorkflow = vi.fn(workflow => {
    const room = store.get(collabRoomIdAtom);
    const own = !room || store.get(openWorkflowAtom)?.id !== room || collabRoom.current?.viewerOfSession();
    open(workflow, own ? `opened-${opened += 1}` : room);
    return true;
  });
  commands = installTestCommands({ services: { importWorkflow } });
  open(workflowNamed('Before', 0), 'before');
  removeGuard = guardFileDrops();
});

afterEach(() => {
  vi.useRealTimers();
  removeGuard();
  for (const dialog of getDialogSnapshot()) act(() => resolveDialog(dialog.id, false));
  act(() => {
    onFileDrag(null, []);
    closeModal('import');
    dismissAllNotifications();
    store.set(openWorkflowAtom, null);
    store.set(collabRoomIdAtom, null);
  });
  collabRoom.current = null;
  commands.dispose();
  page.remove();
  logged.logError.mockReset();
});

describe('a workflow file dropped on the canvas', () => {
  it.each([
    ['a picture', () => pngFile('picture.png', workflowNamed('Exported'))],
    ['a JSON file', () => jsonFile('workflow.json', workflowNamed('Exported'))],
  ])('opens from %s', async (_what, file) => {
    const { event, dataTransfer } = dropOn(at('.inside'), file());
    expect(event.defaultPrevented).toBe(true);
    expect(dataTransfer.dropEffect).toBe('copy');
    await waitFor(() => expect(messages()).toEqual([{ tone: 'success', title: 'Workflow opened', message: 'Exported' }]));
    expect(importWorkflow).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ name: 'Exported', nodes: workflowNamed('Exported').nodes }));
  });

  it('is taken from a text node of the canvas too', async () => {
    dropOn(at('.inside').firstChild!, jsonFile('workflow.json', workflowNamed('On text')));
    await waitFor(() => expect(importWorkflow).toHaveBeenCalledOnce());
  });

  it('opens each file of a drop in turn, in the services the shell offers by then', async () => {
    const later = vi.fn((workflow: Workflow) => { open(workflow, 'second'); return true; });
    importWorkflow.mockImplementation(workflow => {
      setTimeout(() => {
        commands.setContext({ services: { ...commands.services, importWorkflow: later } } as never);
        open(workflow, 'first');
      }, 50);
      return true;
    });
    dropOn(at('.main-canvas'), jsonFile('a.json', workflowNamed('A')), pngFile('b.png', workflowNamed('B')));
    await waitFor(() => expect(messages()).toEqual([{ tone: 'success', title: '2 workflows opened', message: 'A, B' }]));
    expect(importWorkflow).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ name: 'A' }));
    expect(later).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ name: 'B' }));
  });

  it('opens the next file after a second when the first never comes on screen', async () => {
    importWorkflow.mockImplementation(() => true);
    dropOn(at('.main-canvas'), jsonFile('a.json', workflowNamed('A')), jsonFile('b.json', workflowNamed('B')));
    await waitFor(() => expect(messages()).toHaveLength(1), { timeout: 4000 });
    expect(importWorkflow).toHaveBeenCalledTimes(2);
  });

  it('opens nothing, and says nothing, before the shell is there', async () => {
    commands.dispose();
    dropOn(at('.main-canvas'), jsonFile('a.json', workflowNamed('A')));
    await act(async () => { await new Promise(resolve => { setTimeout(resolve, 50); }); });
    expect(messages()).toEqual([]);
  });
});

describe('a file beside the canvas', () => {
  it.each(['.topbar button', '.text'])('is refused on %s, and opens nothing', async selector => {
    const { event, dataTransfer } = drag('dragover', at(selector));
    expect(event.defaultPrevented).toBe(true);
    expect(dataTransfer.dropEffect).toBe('none');
    const dropped = drag('drop', at(selector), { files: [jsonFile('a.json', workflowNamed('A'))] });
    expect(dropped.event.defaultPrevented).toBe(true);
    await act(async () => { await new Promise(resolve => { setTimeout(resolve, 50); }); });
    expect(importWorkflow).not.toHaveBeenCalled();
    expect(messages()).toEqual([]);
    expect(frame()).toBeNull();
  });

  it('is left to a file field, which takes it itself', () => {
    const { event, dataTransfer } = dropOn(at('[type=file]'), jsonFile('a.json', workflowNamed('A')));
    expect(event.defaultPrevented).toBe(false);
    expect(dataTransfer.dropEffect).toBe('move');
  });

  it('is refused by a workflow tab, which takes only tabs', () => {
    render(<WorkflowTabs tabs={[{ id: 'a', name: 'Alpha', save: SAVED }]} active={0} onChange={vi.fn()} onClose={vi.fn()} onCloseMany={vi.fn()} onAdd={vi.fn()} onReorder={vi.fn()} />);
    expect(drag('dragover', screen.getByText('Alpha')).dataTransfer.dropEffect).toBe('none');
  });

  it('still reaches the DOI upload', async () => {
    const onFile = vi.fn();
    render(<DoiUploadOverlay request={{ paperTitle: 'A paper', onFile, onCancel: vi.fn() } as never} />);
    const pdf = new File(['%PDF'], 'paper.pdf');
    dropOn(screen.getByText('A paper'), pdf);
    expect(onFile).toHaveBeenCalledExactlyOnceWith(pdf);
    await act(async () => { await Promise.resolve(); });
    expect(importWorkflow).not.toHaveBeenCalled();
    expect(messages()).toEqual([]);
  });

  it('opens nothing on a dialog that a node of the canvas shows over the page', async () => {
    const onCanvasDrop = vi.fn();
    render(
      <div className="main-canvas" onDrop={onCanvasDrop}>
        {createPortal(<div role="dialog">Choose a file</div>, document.body)}
      </div>,
    );
    const { event, dataTransfer } = dropOn(screen.getByRole('dialog'), jsonFile('a.json', workflowNamed('A')));
    // React hands the event to the canvas: the place in the page decides, not that.
    expect(onCanvasDrop).toHaveBeenCalledOnce();
    expect(event.defaultPrevented).toBe(true);
    expect(dataTransfer.dropEffect).toBe('none');
    await act(async () => { await new Promise(resolve => { setTimeout(resolve, 50); }); });
    expect(importWorkflow).not.toHaveBeenCalled();
  });
});

describe('drags that are no file from the desktop', () => {
  const PICTURE_IN_PAGE = ['text/uri-list', 'text/html', 'Files'];

  it('leaves a picture dragged inside the page alone', async () => {
    drag('dragstart', at('.inside'), { types: PICTURE_IN_PAGE });
    for (const type of ['dragenter', 'dragover', 'drop']) {
      const { event } = drag(type, at('.main-canvas'), { types: PICTURE_IN_PAGE, files: [pngFile('result.png', workflowNamed('Embedded'))] });
      expect(event.defaultPrevented).toBe(false);
    }
    await act(async () => { await new Promise(resolve => { setTimeout(resolve, 50); }); });
    expect(isDragging()).toBe(false);
    expect(frame()).toBeNull();
    expect(importWorkflow).not.toHaveBeenCalled();
    // The next one, from another window, is a file like any other.
    drag('dragend', at('.inside'), { types: PICTURE_IN_PAGE });
    expect(drag('dragover', at('.main-canvas'), { types: PICTURE_IN_PAGE }).event.defaultPrevented).toBe(true);
  });

  it('takes a file from the desktop also when a drag of the page never said it ended', async () => {
    drag('dragstart', at('.inside'), { types: PICTURE_IN_PAGE });
    dropOn(at('.main-canvas'), jsonFile('a.json', workflowNamed('A')));
    await waitFor(() => expect(importWorkflow).toHaveBeenCalledOnce());
  });

  it('lets text, and what the editor itself drags, pass', () => {
    expect(drag('dragover', at('.main-canvas'), { types: ['text/plain'] }).event.defaultPrevented).toBe(false);
    expect(drag('dragover', at('.topbar'), { types: [NODE_DRAG_TYPE] }).event.defaultPrevented).toBe(false);
    expect(isDragging()).toBe(false);
  });

  it('still adds a node type and a file of the Files panel to the canvas, and a path to a file field', async () => {
    const objectInfo = {
      debug: { id: 'debug', display_name: 'Debug', category: 'utils' },
      input_file: { id: 'input_file', display_name: 'Input File', category: 'io', input_types: { required: { file: { type: 'STRING', default: '' } } } },
    } as unknown as ObjectInfo;
    const commitHistoryPatch = vi.fn((_patch: { nodes?: Workflow['nodes'] }) => true);
    const onCommit = vi.fn();
    render(
      <div className="main-canvas" data-testid="canvas" onDragOver={canvasDragOver} onDrop={createWorkspaceFileDrop({
        objectInfo, canvasRef: { current: null }, activeWorkflowRef: { current: { nodes: [], edges: [] } }, commitHistoryPatch, handleImport: vi.fn(),
      })}>
        <ParamControl variant="node" pKey="file" spec={{ type: 'FILE' }} value="" optional={false} onCommit={onCommit} />
      </div>,
    );
    const canvas = screen.getByTestId('canvas');
    const added = () => commitHistoryPatch.mock.calls.map(([patch]) => patch.nodes?.map(node => node.type));

    expect(drag('dragover', canvas, { types: [NODE_DRAG_TYPE] }).dataTransfer.dropEffect).toBe('copy');
    drag('drop', canvas, { types: [NODE_DRAG_TYPE], data: { [NODE_DRAG_TYPE]: 'debug' } });
    expect(added()).toEqual([['debug']]);

    const row = { types: [WORKSPACE_FILE_DRAG], data: { [WORKSPACE_FILE_DRAG]: 'uploads/reads.fastq' } };
    expect(drag('drop', canvas, row).event.defaultPrevented).toBe(true);
    await waitFor(() => expect(added()).toEqual([['debug'], ['input_file']]));

    drag('drop', screen.getByLabelText('File'), row);
    expect(onCommit).toHaveBeenCalledExactlyOnceWith('uploads/reads.fastq');
    expect(added()).toHaveLength(2);

    // A file of the team's cloud storage: the step is named by the file, not
    // by the random id the key carries; the field keeps the whole key.
    const key = 'uploads/t1/32__reads.csv';
    drag('drop', canvas, { types: [WORKSPACE_FILE_DRAG], data: { [WORKSPACE_FILE_DRAG]: key } });
    await waitFor(() => expect(added()).toHaveLength(3));
    const [cloudStep] = commitHistoryPatch.mock.calls[2][0].nodes!;
    expect([cloudStep.ui?.title, cloudStep.params.file]).toEqual(['reads.csv', key]);
  });
});

describe('the frame that says a file is taken', () => {
  beforeEach(() => { vi.useFakeTimers(); });
  const loaded = () => act(async () => { await vi.advanceTimersByTimeAsync(0); });
  const after = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });

  it('is on the canvas while the file is over it, and the page knows of the drag wherever it is', async () => {
    drag('dragenter', at('.topbar'));
    await loaded();
    expect([frame(), isDragging()]).toEqual([null, true]);
    drag('dragover', at('.inside'));
    await loaded();
    expect([frame(), isDragging()]).toEqual(['Drop to open the workflow', true]);
    drag('dragover', at('.topbar'));
    await loaded();
    expect([frame(), isDragging()]).toEqual([null, true]);
  });

  it('goes with the drop', async () => {
    drag('dragover', at('.main-canvas'));
    await loaded();
    drag('drop', at('.main-canvas'), { files: [new File(['x'], 'x.txt')] });
    await loaded();
    expect([frame(), isDragging()]).toEqual([null, false]);
  });

  it('goes when the drag leaves the window, not when it moves from one part of the page to another', async () => {
    drag('dragover', at('.main-canvas'));
    await loaded();
    drag('dragleave', at('.main-canvas'), { relatedTarget: at('.inside') });
    await after(200);
    expect(frame()).not.toBeNull();
    // A browser that names no element at an inner edge goes on with dragover.
    drag('dragleave', at('.main-canvas'));
    await after(50);
    drag('dragover', at('.inside'));
    await after(200);
    expect(frame()).not.toBeNull();
    drag('dragleave', at('.main-canvas'));
    await after(101);
    expect([frame(), isDragging()]).toEqual([null, false]);
  });

  it('goes a second after the last sign of a drag that was cancelled', async () => {
    drag('dragover', at('.main-canvas'));
    await after(900);
    drag('dragover', at('.main-canvas'));
    await after(900);
    expect(frame()).not.toBeNull();
    await after(101);
    expect([frame(), isDragging()]).toEqual([null, false]);
  });

  it('speaks the language of the editor', async () => {
    await act(() => setLanguage('es'));
    drag('dragover', at('.main-canvas'));
    await loaded();
    expect(frame()).toBe('Suelta para abrir el flujo de trabajo');
  });
});

describe('a file that does not open', () => {
  const tooLarge = () => {
    const file = pngFile('large.png', workflowNamed('Large'));
    Object.defineProperty(file, 'size', { value: 20 * 1024 * 1024 + 1 });
    file.arrayBuffer = vi.fn();
    return file;
  };
  const folder = () => {
    const file = new File([], 'folder.png');
    file.arrayBuffer = () => Promise.reject(new DOMException('a folder', 'NotReadableError'));
    return file;
  };
  const LOCAL = 'Only workflow files open here. Put data files into the workspace folder shown in the Files panel, then choose them with Browse in a node.';

  it.each([
    ['a picture without a workflow', () => plainPng('plot.png'),
      '"plot.png": This picture carries no BioNodulo workflow. Export the workflow as Image to get one that does; a program that saves the picture again can remove it.'],
    ['other JSON', () => jsonFile('settings.json', { a: 1 }), '"settings.json": There is no BioNodulo workflow in it.'],
    ['a workflow whose name is no text', () => jsonFile('odd.json', { ...workflowNamed('x'), name: { a: 1 } }), '"odd.json": There is no BioNodulo workflow in it.'],
    ['broken JSON', () => new File(['{"nodes": ['], 'cut.json'), '"cut.json": It is damaged: this is not valid JSON.'],
    ['a file that cannot be read', folder, '"folder.png": It could not be read. A folder cannot be opened.'],
    ['a file over the limit', tooLarge, '"large.png": It is larger than 20 MB.'],
    ['a data file', () => new File(['@r1'], 'reads.fastq'), `"reads.fastq": ${LOCAL}`],
    ['a folder without an extension', () => new File([], 'results'), `"results": ${LOCAL}`],
  ])('is named with the reason: %s', async (_what, make, message) => {
    const file = make();
    dropOn(at('.main-canvas'), file);
    await waitFor(() => expect(messages()).toEqual([{ tone: 'warning', title: 'The file was not opened', message }]));
    expect(importWorkflow).not.toHaveBeenCalled();
    if (file.name === 'large.png') expect(file.arrayBuffer).not.toHaveBeenCalled();
  });

  it('says where data files go in the hosted editor, and to a guest of someone else\'s host only that they do not open', async () => {
    commands.setContext({ editorMode: true });
    dropOn(at('.main-canvas'), new File(['a,b'], 'table.csv'));
    await waitFor(() => expect(messages()[0]?.message).toBe('"table.csv": Only workflow files open here. Upload data files in the Files panel.'));
    act(() => dismissAllNotifications());
    commands.setContext({ editorMode: false, hostGuest: true });
    dropOn(at('.main-canvas'), new File(['a,b'], 'table.csv'));
    await waitFor(() => expect(messages()[0]?.message).toBe('"table.csv": Only workflow files open here.'));
  });

  it('is refused when the import cannot open it', async () => {
    const broken = new Error('trim is not a function');
    importWorkflow.mockImplementation(() => { throw broken; });
    dropOn(at('.main-canvas'), jsonFile('a.json', workflowNamed('A')));
    await waitFor(() => expect(messages()).toEqual([{ tone: 'warning', title: 'The file was not opened', message: '"a.json": There is no BioNodulo workflow in it.' }]));
    expect(logged.logError).toHaveBeenCalledWith('fileDrop.open', broken);
  });

  it.each(['', ', on a shared workflow too'])('is answered also when the browser hands over no file%s', async where => {
    if (where) share(workflowNamed('Ours'));
    dropOn(at('.main-canvas'));
    await waitFor(() => expect(messages()).toEqual([
      { tone: 'warning', title: 'The file was not opened', message: 'It could not be read. A folder cannot be opened.' },
    ]));
  });

  it('is named in one message for the whole drop, by reason, while the workflows open', async () => {
    dropOn(at('.main-canvas'), new File(['@r1'], 'a.fastq'), pngFile('w.png', workflowNamed('W')), new File(['@r1'], 'b.fastq'),
      new File(['rule all:'], 'Snakefile'), new File(['{'], 'cut.json'));
    await waitFor(() => expect(messages()).toHaveLength(1));
    expect(messages()[0]).toEqual({
      tone: 'warning', title: '4 files were not opened',
      message: `"a.fastq", "b.fastq": ${LOCAL} "Snakefile": Drop it alone to review it in the Import dialog. "cut.json": It is damaged: this is not valid JSON.`,
    });
    expect(importWorkflow).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ name: 'W' }));
    expect(store.get(activeModalAtom)).toBeNull();
  });

  it('is counted as not opened, at once, when the import refused it', async () => {
    importWorkflow.mockImplementation(() => false);
    const started = performance.now();
    dropOn(at('.main-canvas'), jsonFile('a.json', workflowNamed('A')));
    await waitFor(() => expect(messages()).toEqual([{
      tone: 'warning', title: 'The file was not opened', message: '"a.json": The account changed while it was being opened. Drop it again.',
    }]));
    expect(performance.now() - started).toBeLessThan(900);
  });

  it('is said to be open before what the import has to say about it, which then is the message shown', async () => {
    const show = importWorkflow.getMockImplementation()!;
    importWorkflow.mockImplementation(workflow => {
      void Promise.resolve().then(() => toast.info('2 nodes had no position in the file'));
      return show(workflow);
    });
    dropOn(at('.main-canvas'), jsonFile('a.json', workflowNamed('A')));
    await waitFor(() => expect(messages().map(item => item.title)).toEqual(['2 nodes had no position in the file', 'Workflow opened']));
  });

  it('opens nothing of a drop of more than ten files', async () => {
    dropOn(at('.main-canvas'), ...Array.from({ length: 11 }, (_, i) => jsonFile(`${i}.json`, workflowNamed(`${i}`))));
    await waitFor(() => expect(messages()).toEqual([{ tone: 'warning', title: 'Drop at most 10 files at a time.', message: undefined }]));
    expect(importWorkflow).not.toHaveBeenCalled();
  });

  it('answers in Spanish', async () => {
    await setLanguage('es');
    dropOn(at('.main-canvas'), new File(['{'], 'roto.json'), new File(['x'], 'datos.csv'));
    await waitFor(() => expect(messages()).toEqual([{
      tone: 'warning', title: 'No se abrieron 2 archivos',
      message: '"roto.json": Está dañado: no es JSON válido. "datos.csv": Aquí solo se abren archivos de flujo de trabajo. Pon los datos en la carpeta de trabajo que muestra el panel Archivos y elígelos con Examinar en un nodo.',
    }]));
  });
});

describe('a file of another program', () => {
  it.each([
    ['Snakefile', 'snakemake'], ['main.nf', 'nextflow'], ['flow.cwl-bundle.json', 'cwl'], ['flow.ga', 'galaxy'],
  ])('%s alone opens the Import dialog with its text and format', async (name, format) => {
    dropOn(at('.main-canvas'), new File(['the source'], name));
    await waitFor(() => expect(store.get(activeModalAtom)).toEqual({ id: 'import', args: { format, source: 'the source' } }));
    expect(importWorkflow).not.toHaveBeenCalled();
    expect(messages()).toEqual([]);
  });
});

describe('a drop on a shared workflow', () => {
  const question = async () => {
    await waitFor(() => expect(getDialogSnapshot()).toHaveLength(1));
    return getDialogSnapshot()[0];
  };
  const settle = () => act(async () => { await new Promise(resolve => { setTimeout(resolve, 50); }); });

  it('asks before it replaces it, and opens nothing on Cancel', async () => {
    share(workflowNamed('Ours'));
    dropOn(at('.main-canvas'), jsonFile('a.json', workflowNamed('Mine')));
    const asked = await question();
    expect(asked).toMatchObject({
      kind: 'confirm', tone: 'danger', title: 'Replace the open workflow?', confirmLabel: 'Replace workflow',
      message: 'Loading "Mine" replaces "Ours" for everyone in this shared session.',
    });
    act(() => resolveDialog(asked.id, false));
    await settle();
    expect(importWorkflow).not.toHaveBeenCalled();
    expect(messages()).toEqual([]);

    dropOn(at('.main-canvas'), jsonFile('a.json', workflowNamed('Mine')));
    const again = await question();
    act(() => resolveDialog(again.id, true));
    await waitFor(() => expect(importWorkflow).toHaveBeenCalledOnce());
    await waitFor(() => expect(messages()).toEqual([{ tone: 'success', title: 'Workflow opened', message: 'Mine' }]));
  });

  it('fills an empty one without a question, and asks the second drop about what the first put there', async () => {
    share(workflowNamed('Empty', 0));
    dropOn(at('.main-canvas'), jsonFile('a.json', workflowNamed('First')));
    dropOn(at('.main-canvas'), jsonFile('b.json', workflowNamed('Second')));
    const asked = await question();
    expect(importWorkflow).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ name: 'First' }));
    expect(asked.message).toBe('Loading "Second" replaces "First" for everyone in this shared session.');
  });

  it('asks about one drop at a time', async () => {
    share(workflowNamed('Ours'));
    dropOn(at('.main-canvas'), jsonFile('a.json', workflowNamed('First')));
    dropOn(at('.main-canvas'), jsonFile('b.json', workflowNamed('Second')));
    const first = await question();
    await settle();
    expect(getDialogSnapshot()).toHaveLength(1);
    act(() => resolveDialog(first.id, true));
    await waitFor(() => expect(getDialogSnapshot()[0]?.message).toBe('Loading "Second" replaces "First" for everyone in this shared session.'));
  });

  it('opens nothing when another shared workflow is open by the time of the answer', async () => {
    share(workflowNamed('Ours'));
    dropOn(at('.main-canvas'), jsonFile('a.json', workflowNamed('Mine')));
    const asked = await question();
    open(workflowNamed('Theirs'), 'other');
    store.set(collabRoomIdAtom, 'other');
    act(() => resolveDialog(asked.id, true));
    await settle();
    expect(importWorkflow).not.toHaveBeenCalled();
  });

  it('is left as it is when the person was made a viewer by the time of the answer: the file opens beside it', async () => {
    share(workflowNamed('Ours'));
    dropOn(at('.main-canvas'), jsonFile('a.json', workflowNamed('Mine')));
    const asked = await question();
    collabRoom.current = roomFor(true);
    act(() => resolveDialog(asked.id, true));
    await waitFor(() => expect(importWorkflow).toHaveBeenCalledOnce());
    expect(store.get(openWorkflowAtom)).toMatchObject({ id: 'opened-1', name: 'Mine' });
  });

  it('is asked about also when it was opened only while the file was read', async () => {
    const file = pngFile('a.png', workflowNamed('Mine'));
    const bytes = await file.arrayBuffer();
    file.arrayBuffer = async () => { share(workflowNamed('Ours')); return bytes; };
    dropOn(at('.main-canvas'), file);
    expect((await question()).message).toBe('Loading "Mine" replaces "Ours" for everyone in this shared session.');
    expect(importWorkflow).not.toHaveBeenCalled();
  });

  it('by a viewer opens each file in a tab of its own, without a question', async () => {
    share(workflowNamed('Ours'), true);
    // In a session the new tab gets a room too, which its owner may write.
    const show = importWorkflow.getMockImplementation()!;
    importWorkflow.mockImplementation(workflow => {
      show(workflow);
      store.set(collabRoomIdAtom, store.get(openWorkflowAtom)!.id);
      collabRoom.current = { canWrite: () => true, viewerOfSession: () => true } as unknown as CollabRoomSync;
      return true;
    });
    dropOn(at('.main-canvas'), ...['A', 'B', 'C'].map(name => jsonFile(`${name}.json`, workflowNamed(name))));
    await waitFor(() => expect(messages()).toEqual([{ tone: 'success', title: '3 workflows opened', message: 'A, B, C' }]));
    expect(importWorkflow.mock.calls.map(([workflow]) => workflow.name)).toEqual(['A', 'B', 'C']);
    expect(store.get(openWorkflowAtom)).toMatchObject({ id: 'opened-3', name: 'C' });
    expect(getDialogSnapshot()).toEqual([]);
  });

  it('is refused for several files at once', async () => {
    share(workflowNamed('Ours'));
    dropOn(at('.main-canvas'), jsonFile('a.json', workflowNamed('A')), jsonFile('b.json', workflowNamed('B')));
    await waitFor(() => expect(messages().map(item => item.title)).toEqual(['In a shared session, drop one file at a time.']));
    await settle();
    expect(importWorkflow).not.toHaveBeenCalled();
    expect(getDialogSnapshot()).toEqual([]);
  });

  it('shows the names in a file as text', async () => {
    const markup = '<img src=x onerror=alert(1)>';
    share(workflowNamed('Ours'));
    render(<ConfirmDialogHost />);
    dropOn(at('.main-canvas'), jsonFile('a.json', { ...workflowNamed(markup), nodes: [{ id: 'n', type: 'debug', position: [0, 0], params: {}, ui: { title: markup } }] }));
    const dialog = await screen.findByRole('dialog', { name: 'Replace the open workflow?' });
    expect(dialog).toHaveTextContent(markup);
    expect(dialog.querySelector('img')).toBeNull();
  });
});

describe('in the editor\'s own tabs', () => {
  /** The tabs, the queue mode and the import as the shell wires them. */
  function mountTabs(triggerRun: () => void) {
    return renderHook(() => {
      const tabs = useWorkflow();
      const active = tabs.activeWorkflow;
      usePublishOpenTab({ workflow: active, workflowNames: {}, catalog: {} });
      importWorkflow.mockImplementation(workflow => Boolean(tabs.addWorkflow(workflow, { distinctName: true })));
      useQueueMode({
        enabled: true, contentKey: runContentKey(active), submitting: false, paused: useQueuePause(active.id) !== null,
        activeNodes: active.nodes, activeWorkflowId: active.id, triggerRun,
      });
      return { ...tabs, mode: useAtomValue(queueModeAtom) };
    });
  }

  it('gives two files of one name names of their own', async () => {
    const { result } = mountTabs(vi.fn());
    dropOn(at('.main-canvas'), jsonFile('one.json', workflowNamed('Same')), pngFile('two.png', workflowNamed('Same')));
    await waitFor(() => expect(messages()).toHaveLength(1));
    expect(result.current.workflows.map(workflow => workflow.name).slice(-2)).toEqual(['Same', 'Same (2)']);
  });

  it.each(['change', 'instant'] as const)('starts no run in the queue mode "%s"', async mode => {
    const triggerRun = vi.fn();
    store.set(queueModeAtom, mode);
    try {
      const { result } = mountTabs(triggerRun);
      expect(result.current.mode).toBe(mode);
      dropOn(at('.main-canvas'), jsonFile('a.json', workflowNamed('A')));
      await waitFor(() => expect(result.current.activeWorkflow.name).toBe('A'));
      // "On change" runs a second and a half after an edit.
      await act(async () => { await new Promise(resolve => { setTimeout(resolve, 1700); }); });
      expect(triggerRun).not.toHaveBeenCalled();
      // The same tab does run once the person edits it.
      if (mode === 'change') {
        const { activeIndex, activeWorkflow } = result.current;
        act(() => { result.current.updateWorkflow(activeIndex, { nodes: activeWorkflow.nodes.map(node => ({ ...node, params: { value: 'edited' } })) }); });
        await waitFor(() => expect(triggerRun).toHaveBeenCalledOnce(), { timeout: 3000 });
      }
    } finally {
      cleanup();
      store.set(queueModeAtom, 'manual');
    }
  });
});
