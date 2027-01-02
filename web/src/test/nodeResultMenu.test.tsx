// The eye in the header of a step opens a list of what the last run left on it,
// after a cloud run and after a run on this computer.
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { ReactFlowProvider } from '@xyflow/react';
import { getDefaultStore } from 'jotai';
import type { ComponentProps } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cloudInviteSessionAtom, type CloudInviteSession } from '../auth/inviteSession';
import BioNode from '../components/canvas/BioNode';
import NodeResultMenu from '../components/canvas/NodeResultMenu';
import '../components/canvas/NodeResults';
import ModalHost from '../features/modals/ModalHost';
import { setLanguage } from '../i18n';
import { cloudConfigAtom, type CloudConfig } from '../state/appAtoms';
import { cloudNodeOutputsAtom, cloudPreviewSelectionAtom } from '../state/cloudPreview';
import { htmlPreviewStateAtom, lightboxImagesAtom, lightboxIndexAtom, lightboxOpenAtom } from '../state/lightboxAtoms';
import { canvasRunScopeAtom, setRuns } from '../state/runs';
import type { RunRecord, Workflow } from '../types';

/** The viewer loads on first use, which takes a busy computer longer than a second. */
const VIEWER = { timeout: 5_000 };

const store = getDefaultStore();
const output = (name: string, size = 2048, folder = 'a') => ({ key: `team/run/${folder}/${name}`, name, size, sha256: 'a'.repeat(64), contentType: '' });
const cloud = (...outputs: ReturnType<typeof output>[]) => act(() => store.set(cloudNodeOutputsAtom, { a: { runId: 'run', outputs } }));
const workflow = { id: 'wf', name: 'W', nodes: [{ id: 'a', type: 'x', position: [0, 0], params: {} }], edges: [] } as unknown as Workflow;
const local = (patch: Partial<RunRecord>) => act(() => {
  setRuns([{
    run_id: 'here', workflow_id: 'wf', workflow_name: 'W', status: 'completed', execution_plan: ['a'],
    node_statuses: [{ node_id: 'a', status: 'completed' }], node_outputs: {}, previews: {}, artifacts: {}, ...patch,
  }]);
  store.set(canvasRunScopeAtom, { workflow, editorMode: false, cloudSources: new Map() });
});
const eye = () => screen.getByRole('button', { name: 'Results of My plot' });
const rows = () => within(screen.getByRole('menu', { name: 'Results of My plot' })).getAllByRole('menuitem');
const texts = () => rows().map(row => row.textContent);

beforeEach(async () => {
  await setLanguage('en');
  store.set(cloudConfigAtom, { editorMode: true, user: { id: 'user' }, team: { id: 'team' } } as CloudConfig);
});
afterEach(() => {
  cleanup();
  act(() => {
    setRuns([]);
    store.set(cloudNodeOutputsAtom, {});
    store.set(cloudInviteSessionAtom, null);
    store.set(cloudConfigAtom, null);
    store.set(cloudPreviewSelectionAtom, null);
    store.set(htmlPreviewStateAtom, null);
    store.set(lightboxOpenAtom, false);
    store.set(canvasRunScopeAtom, { workflow: null, editorMode: false, cloudSources: new Map() });
  });
});

describe('the eye after a cloud run', () => {
  it('lists the results with their size, a picture first, and opens the chosen one', () => {
    cloud(output('table.tsv'), output('report.html', 500), output('plot.png', 3 * 1024 * 1024));
    render(<NodeResultMenu nodeId="a" title="My plot" />);
    expect(eye()).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(eye());
    expect(eye()).toHaveAttribute('aria-expanded', 'true');
    expect(texts()).toEqual(['plot.png3.0 MB', 'table.tsv2.0 KB', 'report.html500 B']);
    expect(rows().every(row => row.querySelector('svg'))).toBe(true);
    fireEvent.click(rows()[1]);
    expect(store.get(cloudPreviewSelectionAtom)).toMatchObject({ runId: 'run', output: { name: 'table.tsv' } });
    expect(screen.queryByRole('menu')).toBeNull();
    expect(document.querySelector('select')).toBeNull();
  });

  it('is a list of one with one result, and tells two of the same name apart', () => {
    cloud(output('plot.png'));
    render(<NodeResultMenu nodeId="a" title="My plot" />);
    fireEvent.click(eye());
    expect(texts()).toEqual(['plot.png2.0 KB']);
    cloud(output('plot.png', 1, 'a/first'), output('plot.png', 1, 'a/second'), output('x.txt', 1));
    expect(texts()).toEqual(['first/plot.png1 B', 'second/plot.png1 B', 'x.txt1 B']);
  });

  it('works with the keyboard and gives the focus back', () => {
    cloud(output('one.png'), output('two.png'));
    render(<NodeResultMenu nodeId="a" title="My plot" />);
    eye().focus();
    fireEvent.keyDown(eye(), { key: 'ArrowDown' });
    expect(rows()[0]).toHaveFocus();
    fireEvent.keyDown(rows()[0], { key: 'ArrowDown' });
    expect(rows()[1]).toHaveFocus();
    fireEvent.keyDown(rows()[1], { key: 'Escape' });
    expect(screen.queryByRole('menu')).toBeNull();
    expect(eye()).toHaveFocus();
  });

  it('keeps its clicks and keys from the step', () => {
    const [clicked, pressed, held] = [vi.fn(), vi.fn(), vi.fn()];
    cloud(output('one.png'), output('two.png'));
    render(<div onClick={clicked} onDoubleClick={clicked} onKeyDown={pressed} onPointerDown={held} onMouseDown={held}>
      <NodeResultMenu nodeId="a" title="My plot" />
    </div>);
    expect(eye()).toHaveClass('nodrag', 'nopan');
    fireEvent.pointerDown(eye());
    fireEvent.mouseDown(eye());
    fireEvent.click(eye());
    fireEvent.doubleClick(eye());
    fireEvent.keyDown(rows()[0], { key: 'ArrowDown' });
    fireEvent.keyDown(rows()[1], { key: 'Enter' });
    fireEvent.click(rows()[1]);
    for (const heard of [clicked, pressed, held]) expect(heard).not.toHaveBeenCalled();
  });

  it('leaves the shortcuts of the editor alone when the focus is back on the eye', () => {
    const [step, editor] = [vi.fn(), vi.fn()];
    const heard = (key: string, held = {}) => {
      step.mockClear();
      editor.mockClear();
      fireEvent.keyDown(document.activeElement!, { key, ...held });
      return [step.mock.calls.length, editor.mock.calls.length];
    };
    cloud(output('one.png'), output('two.png'));
    render(<div onKeyDown={step}><NodeResultMenu nodeId="a" title="My plot" /></div>);
    window.addEventListener('keydown', editor);
    try {
      fireEvent.click(eye());
      expect(rows()[0]).toHaveFocus();
      expect(heard('s', { ctrlKey: true })).toEqual([0, 0]);
      fireEvent.keyDown(rows()[0], { key: 'Escape' });
      expect(eye()).toHaveFocus();
      for (const [key, held] of [
        ['s', { ctrlKey: true }], ['z', { metaKey: true }], ['Enter', { ctrlKey: true }], ['ArrowDown', { altKey: true }], ['Delete', {}],
      ] as const) expect(heard(key, held), key).toEqual([1, 1]);
      expect(screen.queryByRole('menu')).toBeNull();
      for (const key of ['Enter', ' ', 'ArrowUp', 'ArrowLeft', 'ArrowRight', 'ArrowDown']) expect(heard(key), key).toEqual([0, 0]);
      expect(rows()[0]).toHaveFocus();
    } finally {
      window.removeEventListener('keydown', editor);
    }
  });

  it('speaks Spanish', async () => {
    await setLanguage('es');
    cloud(output('plot.png'));
    render(<NodeResultMenu nodeId="a" title="My plot" />);
    expect(screen.getByRole('button', { name: 'Resultados de My plot' })).toBeInTheDocument();
  });

  it('is not there for a guest without rights, nor without a result', () => {
    render(<NodeResultMenu nodeId="a" title="My plot" />);
    expect(screen.queryByRole('button')).toBeNull();
    cloud(output('plot.png'));
    expect(eye()).toBeInTheDocument();
    act(() => store.set(cloudInviteSessionAtom, { member: false } as CloudInviteSession));
    expect(screen.queryByRole('button')).toBeNull();
  });
});

describe('the eye after a run on this computer', () => {
  it('lists the files of the step, with the sizes the record of the run has', () => {
    render(<NodeResultMenu nodeId="a" title="My plot" />);
    local({
      node_outputs: { a: { count: 3, table: 'D:\\r\\a\\genes.tsv', folder: 'D:\\r\\a\\parts', plot: 'D:\\r\\a\\ma.png' } },
      previews: { a: 'D:\\r\\a\\pca.png' }, pictures: { a: ['D:\\r\\a\\ma.png', 'D:\\r\\a\\pca.png'] },
      file_sizes: { 'D:\\r\\a\\genes.tsv': 2048, 'D:\\r\\a\\parts': 4096 },
    });
    fireEvent.click(eye());
    expect(texts()).toEqual(['ma.png', 'pca.png', 'genes.tsv2.0 KB', 'parts']);
    fireEvent.click(rows()[1]);
    expect(store.get(lightboxImagesAtom).map(image => image.filename)).toEqual(['ma.png', 'pca.png']);
    expect(store.get(lightboxIndexAtom)).toBe(1);
    fireEvent.click(eye());
    fireEvent.click(rows()[2]);
    expect(store.get(htmlPreviewStateAtom)).toMatchObject({ filename: 'genes.tsv' });
  });

  it('has a report the step only shows, and leaves out the page the engine makes of any file', () => {
    render(<NodeResultMenu nodeId="a" title="My plot" />);
    local({ previews: { a: '/r/a/_head_preview/head_preview.html' }, node_outputs: { a: { count: 3 } } });
    expect(screen.queryByRole('button')).toBeNull();
    // The page of a preview step is its result, as after a cloud run.
    for (const page of ['report.html', 'table.html']) {
      local({ previews: { a: `/r/a/${page}` }, node_outputs: { a: { count: 3 } } });
      fireEvent.click(eye());
      expect(texts()).toEqual([page]);
      fireEvent.click(eye());
    }
  });

  it('lists what an earlier run left when the last one ran other steps', () => {
    render(<NodeResultMenu nodeId="a" title="My plot" />);
    local({ previews: { a: '/r/a/plot.png' } });
    act(() => setRuns(runs => [{ ...runs[0], run_id: 'later', execution_plan: ['b'], node_statuses: [], previews: {} }, ...runs]));
    fireEvent.click(eye());
    fireEvent.click(rows()[0]);
    expect(store.get(lightboxImagesAtom)[0].src).toBe('/api/previews/here/a?path=%2Fr%2Fa%2Fplot.png');
  });
});

describe('a result opened from the eye', () => {
  const CONTENTS = { 'genes.csv': 'gene,n\n"TP53, wild",12\n', 'stats.json': '{"reads":12345678901234567890}', 'notes.md': '# What was done\n' };
  const NAMES = Object.keys(CONTENTS) as (keyof typeof CONTENTS)[];
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => new Response(CONTENTS[NAMES.find(name => decodeURIComponent(String(input)).endsWith(name))!]));
  beforeEach(() => { vi.stubGlobal('fetch', fetchMock); });
  afterEach(() => { vi.unstubAllGlobals(); });

  it.each(['this computer', 'the cloud'])('is shown by its kind after a run on %s', async place => {
    render(<><NodeResultMenu nodeId="a" title="My plot" /><ModalHost /></>);
    if (place === 'the cloud') cloud(...NAMES.map(name => output(name, CONTENTS[name].length)));
    else local({ node_outputs: { a: Object.fromEntries(NAMES.map((name, index) => [`o${index}`, `/r/a/${name}`])) } });
    const open = (name: string) => {
      fireEvent.click(eye());
      fireEvent.click(rows().find(row => row.textContent!.startsWith(name))!);
    };
    const close = () => {
      fireEvent.keyDown(screen.getByRole('dialog'), { key: 'Escape' });
      expect(screen.queryByRole('dialog')).toBeNull();
    };
    open('genes.csv');
    expect(await screen.findByRole('cell', { name: 'TP53, wild' }, VIEWER)).toBeInTheDocument();
    close();
    open('stats.json');
    expect(await screen.findByText('12345678901234567890', undefined, VIEWER)).toHaveClass('file-json-number');
    close();
    open('notes.md');
    expect(await screen.findByRole('heading', { name: 'What was done' }, VIEWER)).toBeInTheDocument();
    close();
  });
});

describe('the header of a step', () => {
  const g = {
    id: 'a', type: 'plot', title: 'My plot', width: 220, height: 80, color: '#334155', inputs: [], outputs: [], linkedParams: [], params: {},
    paramLayers: null, shape: 'default',
  };
  const props = { id: 'a', selected: false, data: { g, categoryLabel: 'plots', missingDependency: false } } as unknown as ComponentProps<typeof BioNode>;

  it.each([false, true])('gets the eye with the results of a cloud run that is not painted on the canvas (collapsed: %s)', async collapsed => {
    const shown = { ...props, data: { ...props.data, g: { ...g, collapsed } } } as typeof props;
    render(<ReactFlowProvider><BioNode {...shown} /></ReactFlowProvider>);
    expect(screen.queryByRole('button', { name: 'Results of My plot' })).toBeNull();
    cloud(output('table.tsv'));
    await waitFor(() => expect(document.querySelector('.bio-node-header')).toContainElement(eye()));
  });
});
