import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { getDefaultStore, useAtomValue } from 'jotai';
import { createRef } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import '../i18n';
import { RightDock, type RightDockProps } from '../components/layout/EditorShell';
import ErrorBoundary from '../components/layout/ErrorBoundary';
import WorkflowCanvas from '../components/canvas/WorkflowCanvas';
import type { WorkflowCanvasRef } from '../components/canvas/canvasModel';
import { rightDockAtom } from '../features/layout/dockLayout';
import { closeRightDock, openRightDock } from '../features/layout/layoutActions';
import { shellLayoutAtom } from '../features/layout/shellLayout';
import { ModalHost } from '../features/modals/ModalHost';
import { activeModalAtom, closeModal, openModal } from '../features/modals/modalRegistry';
import { hasOpenModalLayer } from '../state/dialogStack';
import { lightboxImagesAtom, lightboxOpenAtom } from '../state/lightboxAtoms';
import { openWorkflowAtom } from '../state/openTab';
import { hasOpenOverlay } from '../state/overlays';
import type { ObjectInfo, Workflow, WorkflowNode } from '../types';
import { CHUNK_RELOAD_FLAG, installPreloadErrorReload, isChunkLoadError } from '../utils/chunkLoad';

// A tab opened before a deploy asks for hashed files the deploy removed: the
// dynamic import of these surfaces rejects with the browser's error. The
// registry modals get a lazy component whose import rejects so; for the
// surfaces that import their code themselves the mocked module throws the same
// error when rendered (vitest replaces an error thrown by a mock factory with
// its own), which reaches the boundary the same way.
const { chunkError } = vi.hoisted(() => ({
  chunkError: (file: string) => new TypeError(`Failed to fetch dynamically imported module: /build/assets/${file}-old.js`),
}));
vi.mock('../features/modals/modalRegistry', async importOriginal => {
  const { createElement, lazy } = await import('react');
  const original = await importOriginal<typeof import('../features/modals/modalRegistry')>();
  const failing = (file: string) => lazy(() => Promise.reject(chunkError(file)));
  return {
    ...original,
    MODALS: {
      ...original.MODALS,
      export: { component: failing('ExportModal') },
      // A download that neither arrives nor fails.
      doctor: { component: lazy(() => new Promise<never>(() => undefined)) },
      // Code that arrives at once.
      shortcuts: { component: lazy(async () => ({ default: () => createElement('div', { role: 'dialog', 'aria-label': 'Keyboard shortcuts' }) })) },
    },
  };
});
vi.mock('../components/modals/AIWorkflowModal', () => ({ default: () => { throw chunkError('AIWorkflowModal'); } }));
vi.mock('../components/modals/ImageLightbox', () => ({ default: () => { throw chunkError('ImageLightbox'); } }));
vi.mock('../features/inspector/InspectorPanel', () => ({ default: () => { throw chunkError('InspectorPanel'); } }));
vi.mock('../api/client', () => ({
  apiGet: vi.fn().mockRejectedValue(new Error('offline')),
  apiGetText: vi.fn().mockRejectedValue(new Error('offline')),
  apiPost: vi.fn().mockRejectedValue(new Error('offline')),
}));

const LOAD_FAILED = 'This part of the editor could not be loaded';
const store = getDefaultStore();

const workflow: Workflow = { id: 'wf', version: '1', app: 'bionodulo', name: 'W', description: '', nodes: [], edges: [], groups: [] };

/** The modal ModalHost shows, as it reads it. */
const activeModalId = () => store.get(activeModalAtom)?.id;

async function errorDialog() {
  return screen.findByRole('dialog', { name: LOAD_FAILED });
}

/** The Close button in the dialog's footer (the × in its header has the same name). */
function clickClose(dialog: HTMLElement) {
  fireEvent.click(within(dialog).getByText('Close'));
}

function expectNothingLeftOpen() {
  expect(screen.queryByRole('dialog')).toBeNull();
  expect(document.querySelector('.modal-overlay')).toBeNull();
  expect(hasOpenModalLayer()).toBe(false);
  expect(hasOpenOverlay()).toBe(false);
}

beforeEach(() => {
  vi.spyOn(console, 'error').mockImplementation(() => undefined);
  // The open workflow, as the shell publishes it.
  store.set(openWorkflowAtom, workflow);
});

afterEach(() => {
  act(() => {
    closeModal('export');
    closeModal('doctor');
    closeRightDock('ai');
    closeRightDock('inspector');
    store.set(lightboxOpenAtom, false);
  });
  cleanup();
  vi.restoreAllMocks();
});

describe('a registry modal whose code is still on its way', () => {
  it('opens with nothing drawn before it when its code arrives at once', async () => {
    // The switch of the registry modals is code of its own: have it here first.
    await import('../features/modals/OpenModal');
    const drawn: string[] = [];
    const observer = new MutationObserver(() => {
      for (const dialog of document.querySelectorAll('[role="dialog"]')) drawn.push(dialog.getAttribute('aria-label') ?? '');
    });
    observer.observe(document.body, { childList: true, subtree: true });
    render(<ModalHost />);
    act(() => openModal('shortcuts'));
    expect(screen.queryByRole('dialog')).toBeNull();
    await screen.findByRole('dialog', { name: 'Keyboard shortcuts' });
    observer.disconnect();
    expect(new Set(drawn)).toEqual(new Set(['Keyboard shortcuts']));
    act(() => closeModal('shortcuts'));
  });

  it('says so in a dialog that its Close closes, and Escape too, so a download that hangs never holds the window', async () => {
    render(<ModalHost />);
    act(() => openModal('doctor'));
    // Nothing for a moment: most modals arrive before anything needs to be said.
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(document.querySelector('.modal-overlay')).toBeNull();
    const waiting = await screen.findByRole('dialog', { name: 'Loading doctor' });
    expect(within(waiting).getByRole('status', { name: 'Loading doctor' })).toBeInTheDocument();
    expect(hasOpenModalLayer()).toBe(true);

    clickClose(waiting);
    expect(activeModalId()).toBeUndefined();
    expectNothingLeftOpen();

    act(() => openModal('doctor'));
    await screen.findByRole('dialog', { name: 'Loading doctor' });
    fireEvent.keyDown(document.activeElement ?? document.body, { key: 'Escape' });
    expect(activeModalId()).toBeUndefined();
    expectNothingLeftOpen();
  });
});

describe('a registry modal whose code fails to load', () => {
  it('shows a closable dialog that Escape closes, and shortcuts work again', async () => {
    render(<ModalHost />);
    act(() => openModal('export'));

    const dialog = await errorDialog();
    expect(dialog).toHaveAttribute('aria-modal', 'true');
    expect(dialog).toHaveTextContent('Failed to fetch dynamically imported module');
    expect(dialog).toHaveTextContent('Reload the page');
    // Trying again cannot work: the failed import is kept by the page.
    expect(screen.queryByRole('button', { name: 'Try again' })).toBeNull();
    expect(screen.getByRole('button', { name: 'Reload' })).toBeInTheDocument();
    expect(hasOpenOverlay()).toBe(true);

    fireEvent.keyDown(document.activeElement ?? document.body, { key: 'Escape' });

    expect(activeModalId()).toBeUndefined();
    expectNothingLeftOpen();
  });

  it('closes with its Close button, and shows the same error when opened again', async () => {
    render(<ModalHost />);
    act(() => openModal('export'));
    clickClose(await errorDialog());
    expect(activeModalId()).toBeUndefined();
    expectNothingLeftOpen();

    act(() => openModal('export'));
    clickClose(await errorDialog());
    expect(activeModalId()).toBeUndefined();
    expectNothingLeftOpen();
  });

  it('closes the AI assistant that could not load, and frees the right side', async () => {
    function Dock() {
      const { rightDock } = useAtomValue(shellLayoutAtom);
      return (
        <RightDock
          dock={rightDock}
          runs={{} as RightDockProps['runs']}
          comments={{} as RightDockProps['comments']}
          workflow={workflow}
          applyWorkflow={vi.fn()}
          aiDrawerRef={vi.fn()}
        />
      );
    }
    render(<Dock />);
    act(() => openRightDock('ai'));
    await errorDialog();
    fireEvent.keyDown(document.activeElement ?? document.body, { key: 'Escape' });
    expect(store.get(rightDockAtom)).toBeNull();
    expectNothingLeftOpen();
  });

  it('closes an image preview that could not load', async () => {
    render(<ModalHost />);
    act(() => {
      store.set(lightboxImagesAtom, [{ src: '/a.png', alt: 'a', filename: 'a.png' }]);
      store.set(lightboxOpenAtom, true);
    });
    await errorDialog();
    fireEvent.keyDown(document.activeElement ?? document.body, { key: 'Escape' });
    expect(store.get(lightboxOpenAtom)).toBe(false);
    expectNothingLeftOpen();
  });
});

describe('the inspector whose code fails to load', () => {
  const objectInfo: ObjectInfo = {
    debug: { id: 'debug', display_name: 'Debug', category: 'Utility', input_types: { required: {} }, return_names: [], return_types: [] },
  };
  const nodes: WorkflowNode[] = [{ id: 'first', type: 'debug', position: [0, 0], params: {}, ui: { title: 'First' } }];

  it('fails inside a dialog, frees the right side and leaves the canvas in place', async () => {
    function Editor() {
      const ref = createRef<WorkflowCanvasRef>();
      const { rightDock } = useAtomValue(shellLayoutAtom);
      return (
        <>
          <WorkflowCanvas ref={ref} nodes={nodes} edges={[]} objectInfo={objectInfo}
            workflowId="inspector" workflowName="Inspector" onNodesChange={vi.fn()} onEdgesChange={vi.fn()}
            onPushHistory={vi.fn()} snapToGrid={false} showMinimap={false} />
          <RightDock
            dock={rightDock}
            runs={{} as RightDockProps['runs']}
            comments={{} as RightDockProps['comments']}
            workflow={workflow}
            applyWorkflow={vi.fn()}
            aiDrawerRef={vi.fn()}
          />
        </>
      );
    }
    render(<Editor />);
    await screen.findByText('First');

    act(() => openRightDock('inspector'));
    const dialog = await errorDialog();
    expect(document.querySelector('.react-flow')).not.toBeNull();
    expect(screen.getByText('First')).toBeInTheDocument();

    clickClose(dialog);
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(store.get(rightDockAtom)).toBeNull();
    expect(document.querySelector('.react-flow')).not.toBeNull();
    expect(screen.getByText('First')).toBeInTheDocument();
    expect(hasOpenOverlay()).toBe(false);
  });
});

describe('ErrorBoundary and a failed code load', () => {
  function Broken({ error }: { error: Error }): never {
    throw error;
  }

  it('offers Reload instead of retry in a panel slot', () => {
    render(<ErrorBoundary name="Nodes" variant="inline"><Broken error={chunkError('NodeLibraryPanel')} /></ErrorBoundary>);
    expect(screen.getByRole('alert')).toHaveTextContent('Nodes crashed');
    expect(screen.getByRole('button', { name: 'Reload' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'retry' })).toBeNull();
  });

  it('keeps Try again for a surface that threw while it rendered', () => {
    render(<ErrorBoundary name="Canvas" variant="panel"><Broken error={new Error('boom')} /></ErrorBoundary>);
    expect(screen.getByRole('button', { name: 'Try again' })).toBeInTheDocument();
  });

  it('names a dialog that threw while it rendered, and closes it', () => {
    const onClose = vi.fn();
    render(<ErrorBoundary name="Export" variant="overlay" onClose={onClose}><Broken error={new Error('boom')} /></ErrorBoundary>);
    const dialog = screen.getByRole('dialog', { name: 'Export crashed' });
    expect(dialog).toHaveTextContent('boom');
    fireEvent.keyDown(document.activeElement ?? document.body, { key: 'Escape' });
    expect(onClose).toHaveBeenCalledOnce();
  });
});

describe('a failed code load while the app starts', () => {
  beforeEach(() => sessionStorage.clear());

  function preloadError(target: Window): Event {
    const event = new Event('vite:preloadError', { cancelable: true });
    target.dispatchEvent(event);
    return event;
  }

  it('recognises the errors browsers give for a module that did not load', () => {
    expect(isChunkLoadError(chunkError('x'))).toBe(true);
    expect(isChunkLoadError(new TypeError('error loading dynamically imported module: https://x/a.js'))).toBe(true);
    expect(isChunkLoadError(new TypeError('Importing a module script failed.'))).toBe(true);
    expect(isChunkLoadError(new Error('Unable to preload CSS for /build/assets/a.css'))).toBe(true);
    expect(isChunkLoadError(new Error('boom'))).toBe(false);
    expect(isChunkLoadError('Failed to fetch dynamically imported module')).toBe(false);
  });

  it('reloads once, and not again when the reload did not help', () => {
    const reload = vi.fn();
    const first = installPreloadErrorReload(window, reload);
    const event = preloadError(window);
    expect(event.defaultPrevented).toBe(true);
    expect(reload).toHaveBeenCalledOnce();
    expect(first.reloading()).toBe(true);
    // The module resolved empty because of the reload: that is no start.
    first.started();
    expect(sessionStorage.getItem(CHUNK_RELOAD_FLAG)).toBe('1');
    first.dispose();

    // The page after the reload fails the same way.
    const second = installPreloadErrorReload(window, reload);
    expect(preloadError(window).defaultPrevented).toBe(false);
    expect(reload).toHaveBeenCalledOnce();
    second.dispose();
  });

  it('leaves a failure after the start to the surface that asked for the code', () => {
    const reload = vi.fn();
    const handler = installPreloadErrorReload(window, reload);
    sessionStorage.setItem(CHUNK_RELOAD_FLAG, '1');
    handler.started();
    expect(sessionStorage.getItem(CHUNK_RELOAD_FLAG)).toBeNull();

    expect(preloadError(window).defaultPrevented).toBe(false);
    expect(reload).not.toHaveBeenCalled();
    handler.dispose();
  });
});
