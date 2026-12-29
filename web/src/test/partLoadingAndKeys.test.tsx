// While a part of the editor is on its way, and just after: keys act on the
// part that was asked for, never on the workflow behind it, and focus goes
// back to where it came from. Real timers: a lazy component and fake timers do
// not mix.
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import ParamControl from '../components/canvas/ParamControl';
import type { WorkflowCanvasRef } from '../components/canvas/canvasModel';
import WorkflowTabs from '../components/layout/WorkflowTabs';
import { inspectorShown, openInspector } from '../features/inspector/inspectorState';
import { closeRightDock } from '../features/layout/layoutActions';
import { ModalHost } from '../features/modals/ModalHost';
import { activeModalAtom, closeModal, openModal } from '../features/modals/modalRegistry';
import { SAVED } from '../features/workflow/saveState';
import { setLanguage } from '../i18n';
import { CUSTOM_ROWS } from '../settings/customRows';
import { SETTING_ROWS, type SettingRowDefinition } from '../settings/settingRows';
import { hasOpenModalLayer } from '../state/dialogStack';
import { setKeybinding } from '../state/keybindings';
import { cloudPreviewSelectionAtom, type CloudPreviewSelection } from '../state/cloudPreview';
import { htmlPreviewStateAtom, lightboxImagesAtom, lightboxOpenAtom } from '../state/lightboxAtoms';
import { openWorkflowAtom } from '../state/openTab';
import { getActivePaletteId, listPalettes, removeCustomPalette, setActivePaletteId } from '../state/palettes';
import type { Workflow } from '../types';
import { installTestCommands, type TestCommands } from './helpers/commands';

// Code that never arrives.
vi.mock('../components/canvas/WorkspaceFilePicker', () => new Promise(() => undefined));
vi.mock('../components/modals/ImageLightbox', () => new Promise(() => undefined));
vi.mock('../components/modals/HtmlPreviewModal', () => new Promise(() => undefined));
vi.mock('../components/modals/CloudOutputPreviewModal', () => new Promise(() => undefined));
vi.mock('../features/modals/modalRegistry', async importOriginal => {
  const { createElement, lazy } = await import('react');
  const { Dialog } = await import('../components/ui/Dialog');
  const original = await importOriginal<typeof import('../features/modals/modalRegistry')>();
  return {
    ...original,
    MODALS: {
      ...original.MODALS,
      export: { component: lazy(() => new Promise<never>(() => undefined)) },
      // Code that arrives soon, as on a fast connection.
      doctor: {
        component: lazy(async () => {
          await new Promise(resolveSoon => setTimeout(resolveSoon, 50));
          return {
            default: ({ onClose }: { onClose: () => void }) => (
              createElement(Dialog, { title: 'Doctor stand-in', onClose, children: createElement('button', null, 'Check') })
            ),
          };
        }),
      },
    },
  };
});
vi.mock('../components/layout/WorkflowTabMenu', () => ({ default: () => { throw new Error('no rows'); } }));
vi.mock('../api/client', () => ({
  ApiError: class ApiError extends Error {},
  apiGet: vi.fn().mockRejectedValue(new Error('offline')),
  apiGetText: vi.fn().mockRejectedValue(new Error('offline')),
  apiPost: vi.fn().mockRejectedValue(new Error('offline')),
}));

const store = getDefaultStore();
const workflow: Workflow = { id: 'wf', version: '1', app: 'bionodulo', name: 'Flow', description: '', nodes: [], edges: [] };
const pause = (ms: number) => act(() => new Promise<void>(resolve => { setTimeout(resolve, ms); }));
const press = (target: Element, key: string, more: KeyboardEventInit = {}) => fireEvent.keyDown(target, { key, code: key, ...more });
const activeModalId = () => store.get(activeModalAtom)?.id;

let commands: TestCommands;
const remove = vi.fn();

beforeEach(async () => {
  await setLanguage('en');
  remove.mockClear();
  store.set(openWorkflowAtom, workflow);
  commands = installTestCommands({
    hasSelection: true,
    canvas: {
      actions: { remove }, getSelectedNodeIds: () => ['step'], getSelectedLinkIds: () => [],
    } as unknown as WorkflowCanvasRef,
  });
});

afterEach(() => {
  act(() => {
    closeModal('export');
    closeModal('doctor');
    store.set(lightboxOpenAtom, false);
    store.set(htmlPreviewStateAtom, null);
    store.set(cloudPreviewSelectionAtom, null);
    closeRightDock('inspector');
  });
  commands.dispose();
  cleanup();
});

/** A press of Ctrl+Z and of Delete, aimed where a person's keys go and at the page. */
function pressEditorKeys() {
  for (const target of [document.activeElement ?? document.body, document.body]) {
    press(target, 'z', { ctrlKey: true });
    press(target, 'Delete');
  }
}

/** The host with a focused button outside it, on which the editor's keys work. */
function hostWithOpener(): HTMLElement {
  render(<><button type="button">Opener</button><ModalHost /></>);
  const opener = screen.getByRole('button', { name: 'Opener' });
  opener.focus();
  press(opener, 'z', { ctrlKey: true });
  press(opener, 'Delete');
  expect(commands.services.undo).toHaveBeenCalledTimes(1);
  expect(remove).toHaveBeenCalledTimes(1);
  commands.services.undo.mockClear();
  remove.mockClear();
  return opener;
}

function expectNoEdit() {
  expect(commands.services.undo).not.toHaveBeenCalled();
  expect(remove).not.toHaveBeenCalled();
}

describe('a registry modal whose code is on its way', () => {
  it('keeps the keys from the workflow from the first moment, and draws nothing', async () => {
    hostWithOpener();
    act(() => openModal('export'));
    pressEditorKeys();
    await pause(20);
    pressEditorKeys();
    expectNoEdit();
    expect(hasOpenModalLayer()).toBe(true);
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(document.querySelector('.modal-overlay')).toBeNull();
    // It lies over the page, so a click lands on it and not on the canvas.
    expect(document.querySelector<HTMLElement>('body > .modal-pending')?.style.zIndex).toContain('--z-modal');
  });

  it.each([['at once', 0], ['once the focus has moved', 20]])('is cancelled by Escape %s, and gives the focus back', async (_when, wait) => {
    const opener = hostWithOpener();
    act(() => openModal('export'));
    if (wait) await pause(wait);
    press(document.activeElement!, 'Escape');
    expect(activeModalId()).toBeUndefined();
    expect(hasOpenModalLayer()).toBe(false);
    expect(opener).toHaveFocus();
    await pause(450);
    expect(screen.queryByRole('dialog')).toBeNull();
  });

  it('gives the focus back when the dialog that arrived is closed', async () => {
    const opener = hostWithOpener();
    act(() => openModal('doctor'));
    const dialog = await screen.findByRole('dialog', { name: 'Doctor stand-in' });
    expect(document.querySelector('.modal-pending')).toBeNull();
    await waitFor(() => expect(dialog).toContainElement(document.activeElement as HTMLElement));
    press(document.activeElement!, 'Escape');
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(hasOpenModalLayer()).toBe(false);
    expect(opener).toHaveFocus();
  });

  it('gives the focus back when the loading dialog came first', async () => {
    const opener = hostWithOpener();
    act(() => openModal('export'));
    await screen.findByRole('dialog', { name: 'Loading...' }, { timeout: 1500 });
    expect(document.querySelector('.modal-pending')).toBeNull();
    pressEditorKeys();
    expectNoEdit();
    press(document.activeElement!, 'Escape');
    expect(hasOpenModalLayer()).toBe(false);
    expect(opener).toHaveFocus();
  });
});

describe('a full-window preview whose code is on its way', () => {
  it.each<[string, () => void, () => boolean]>([
    ['the image lightbox', () => {
      store.set(lightboxImagesAtom, [{ src: 'a.png', alt: 'a', filename: 'a.png' }]);
      store.set(lightboxOpenAtom, true);
    }, () => store.get(lightboxOpenAtom)],
    ['the HTML preview', () => store.set(htmlPreviewStateAtom, { src: 'a.html', filename: 'a.html' }), () => store.get(htmlPreviewStateAtom) !== null],
    ['the cloud output preview', () => store.set(cloudPreviewSelectionAtom, {} as CloudPreviewSelection), () => store.get(cloudPreviewSelectionAtom) !== null],
  ])('%s keeps the keys, then says that it is loading, and Escape closes it', async (_name, open, isOpen) => {
    const opener = hostWithOpener();
    act(open);
    pressEditorKeys();
    expectNoEdit();
    expect(screen.queryByRole('dialog')).toBeNull();
    const waiting = await screen.findByRole('dialog', { name: 'Loading...' }, { timeout: 1500 });
    expect(within(waiting).getByRole('button', { name: 'Close' })).toBeInTheDocument();
    press(document.activeElement!, 'Escape');
    expect(isOpen()).toBe(false);
    expect(hasOpenModalLayer()).toBe(false);
    expect(opener).toHaveFocus();
  });
});

describe('Browse on a file field while the picker is on its way', () => {
  it('is cancelled by Escape on the Browse button', async () => {
    render(<ParamControl variant="node" pKey="file" spec={{ type: 'FILE' }} value="" optional={false} onCommit={vi.fn()} />);
    const browse = screen.getByRole('button', { name: 'Browse for File' });
    browse.focus();
    fireEvent.click(browse);
    press(document.activeElement!, 'Escape');
    await pause(500);
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(hasOpenModalLayer()).toBe(false);
    expect(browse).toHaveFocus();
  });
});

describe('a tab menu that throws', () => {
  it.each([['en', 'Tab menu crashed'], ['es', 'Menú de la pestaña falló']] as const)('is named in words (%s)', async (language, title) => {
    await setLanguage(language);
    vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} });
    const errors = vi.spyOn(console, 'error').mockImplementation(() => undefined);
    try {
      render(<WorkflowTabs tabs={[{ id: 'a', name: 'Alpha', save: SAVED }]} active={0} onChange={vi.fn()} onClose={vi.fn()} onCloseMany={vi.fn()} onAdd={vi.fn()} />);
      fireEvent.contextMenu(screen.getByText('Alpha'));
      expect(await screen.findByRole('dialog', { name: title })).toBeInTheDocument();
    } finally {
      cleanup();
      errors.mockRestore();
      vi.unstubAllGlobals();
    }
  });
});

describe('the key of the Inspector in its own search box', () => {
  function searchBox() {
    act(() => openInspector());
    render(
      <>
        <button type="button">Elsewhere</button>
        <div className="react-flow__node selected" tabIndex={0}>Node</div>
        <div data-dock="inspector"><input type="search" data-inspector-focus="" /></div>
        <input type="text" />
      </>,
    );
    const box = screen.getByRole('searchbox');
    box.focus();
    expect(inspectorShown()).toBe(true);
    return box;
  }
  const f4 = (target: Element) => act(() => { press(target, 'F4'); });

  it('closes it and puts the focus on the selected node', () => {
    f4(searchBox());
    expect(inspectorShown()).toBe(false);
    expect(screen.getByText('Node')).toHaveFocus();
  });

  it('does not open and close in turn while the key is held down', () => {
    const box = searchBox();
    act(() => { press(box, 'F4', { repeat: true }); });
    expect(inspectorShown()).toBe(true);
    act(() => { press(document.body, 'F4', { repeat: true }); });
    expect(inspectorShown()).toBe(true);
  });

  it('puts the focus where the Inspector was opened from when no node is selected', () => {
    render(<button type="button">Origin</button>);
    screen.getByRole('button', { name: 'Origin' }).focus();
    const box = searchBox();
    screen.getByText('Node').classList.remove('selected');
    f4(box);
    expect(screen.getByRole('button', { name: 'Origin' })).toHaveFocus();
  });

  it('leaves the focus alone when it is not in the Inspector', () => {
    searchBox();
    const elsewhere = screen.getByRole('button', { name: 'Elsewhere' });
    elsewhere.focus();
    f4(elsewhere);
    expect(inspectorShown()).toBe(false);
    expect(elsewhere).toHaveFocus();
  });

  it('does nothing in another text field', () => {
    searchBox();
    f4(screen.getByRole('textbox'));
    expect(inspectorShown()).toBe(true);
  });

  it.each<[string, KeyboardEventInit & { key: string }, boolean]>([
    ['I', { key: 'i', code: 'KeyI' }, true],
    ['Shift+I', { key: 'I', code: 'KeyI', shiftKey: true }, true],
    ['Alt+I', { key: 'i', code: 'KeyI', altKey: true }, true],
    // What AltGr sends on Windows.
    ['Ctrl+Alt+E', { key: 'e', code: 'KeyE', ctrlKey: true, altKey: true }, true],
    ['Ctrl+I', { key: 'i', code: 'KeyI', ctrlKey: true }, false],
    ['Shift+F4', { key: 'F4', code: 'F4', shiftKey: true }, false],
    ['F11', { key: 'F11', code: 'F11' }, false],
  ])('bound to %s: a key that types is typed, another one closes', (binding, event, staysOpen) => {
    const box = searchBox();
    act(() => setKeybinding('inspector.toggle', binding));
    let typed = true;
    act(() => { typed = fireEvent.keyDown(box, event); });
    expect(inspectorShown()).toBe(staysOpen);
    expect(typed).toBe(staysOpen);
  });
});

describe('the theme maker', () => {
  const FAINT = 'This accent colour is hard to see on this surface colour, so the keyboard focus ring will be faint.';

  it('says when the accent is hard to see on the surface, and still saves', () => {
    const Row = CUSTOM_ROWS.paletteMaker;
    const row = SETTING_ROWS.find(entry => entry.key === 'appearance.paletteMaker') as SettingRowDefinition;
    const active = getActivePaletteId();
    render(<Row row={row} collab={{}} />);
    // There from the start: a live region is read out when its text changes.
    const status = screen.getByRole('status');
    expect(status).toBeEmptyDOMElement();
    const set = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
    set('Accent', '#1d4ed8');
    expect(status).toBeEmptyDOMElement();
    set('Surface', '#1a1a1a');
    expect(status).toHaveTextContent(FAINT);

    fireEvent.change(screen.getByLabelText('Theme name'), { target: { value: 'Faint probe' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save theme' }));
    const saved = listPalettes().find(palette => palette.name === 'Faint probe');
    expect(saved?.light).toMatchObject({ accent: '#1d4ed8', surface: '#1a1a1a' });

    set('Surface', '#ffffff');
    expect(status).toBeEmptyDOMElement();
    act(() => {
      setActivePaletteId(active);
      removeCustomPalette(saved!.id);
    });
  });
});
