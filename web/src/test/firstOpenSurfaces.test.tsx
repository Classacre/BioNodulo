// A surface opened for the first time shows nothing, or all of itself, never a
// small box that jumps: the loading dialog of a dialog panel and of a registry
// modal waits past the 300 ms React holds a fallback, and the right dock's
// frame is drawn in the frame in which the panel area opens. The code of a
// surface arrives when a case says so, and the delay of the loading dialog runs
// on fake timers: only setTimeout and clearTimeout are faked, and react-dom and
// its scheduler took the real ones when the static imports above loaded them,
// so a lazy component still arrives while the clock stands still.
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { getDefaultStore, useAtomValue } from 'jotai';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { RightDock, type RightDockProps } from '../components/layout/EditorShell';
import { closeRightDock, openPanel, openRightDock } from '../features/layout/layoutActions';
import { shellLayoutAtom } from '../features/layout/shellLayout';
import { ModalHost } from '../features/modals/ModalHost';
import { closeModal, openModal } from '../features/modals/modalRegistry';
// ModalHost loads this one with the first modal that opens. Loaded here, so
// that no case pays for compiling it while it measures a delay.
import '../features/modals/OpenModal';
import PanelDock from '../features/panels/PanelDock';
import type { PanelHostContext } from '../features/panels/panelRegistry';
import { setLanguage } from '../i18n';
import { openPanelsAtom, rightDockedPanelsAtom } from '../state/layoutAtoms';
import { openWorkflowAtom } from '../state/openTab';
import type { Workflow } from '../types';

// One millisecond under LOADING_DIALOG_DELAY_MS, written out rather than read
// from the component: with the constant a shortened delay would still pass, and
// it is well above the 300 ms React holds a fallback it has shown.
const JUST_BEFORE_THE_DIALOG_MS = 399;

// Code that arrives when a case lets it in; code that never arrives.
const arriving = vi.hoisted(() => {
  const awaited = () => {
    let arrive = () => {};
    const file = new Promise<void>(resolve => { arrive = resolve; });
    return { file, arrive };
  };
  return { templates: awaited(), doctor: awaited() };
});
vi.mock('../components/panels/TemplatesPanel', async () => {
  await arriving.templates.file;
  return { default: () => <div role="dialog" aria-label="Templates stand-in" /> };
});
vi.mock('../components/panels/SettingsPanel', () => new Promise(() => undefined));
vi.mock('../components/layout/RunsDrawer', () => new Promise(() => undefined));
vi.mock('../features/inspector/InspectorPanel', () => new Promise(() => undefined));
vi.mock('../features/modals/modalRegistry', async importOriginal => {
  const { createElement, lazy } = await import('react');
  const original = await importOriginal<typeof import('../features/modals/modalRegistry')>();
  return {
    ...original,
    MODALS: {
      ...original.MODALS,
      doctor: {
        component: lazy(async () => {
          await arriving.doctor.file;
          return { default: () => createElement('div', { role: 'dialog', 'aria-label': 'Doctor stand-in' }) };
        }),
      },
      // A download that neither arrives nor fails.
      toolAtlas: { component: lazy(() => new Promise<never>(() => undefined)) },
    },
  };
});
vi.mock('../api/client', () => ({
  ApiError: class ApiError extends Error {},
  apiGet: vi.fn().mockRejectedValue(new Error('offline')),
  apiGetText: vi.fn().mockRejectedValue(new Error('offline')),
  apiPost: vi.fn().mockRejectedValue(new Error('offline')),
}));

const store = getDefaultStore();
const host = { workflow: { id: 'wf' } } as PanelHostContext;
const workflow: Workflow = { id: 'wf', version: '1', app: 'bionodulo', name: 'Flow', description: '', nodes: [], edges: [] };

/** Only the dialog's own timers: the clock of react-dom and of jsdom stays real. */
const useDialogClock = () => vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] });

/** Every dialog that was drawn while `body` ran, by the text it held. */
async function dialogsDrawnDuring(body: () => Promise<void>): Promise<string[]> {
  const drawn: string[] = [];
  const observer = new MutationObserver(() => {
    for (const dialog of document.querySelectorAll('[role="dialog"]')) drawn.push(dialog.getAttribute('aria-label') ?? dialog.textContent ?? '');
  });
  observer.observe(document.body, { childList: true, subtree: true });
  try {
    await body();
  } finally {
    observer.disconnect();
  }
  return drawn;
}

beforeEach(async () => {
  await setLanguage('en');
  store.set(openWorkflowAtom, workflow);
});

afterEach(() => {
  vi.useRealTimers();
  act(() => {
    store.set(openPanelsAtom, []);
    store.set(rightDockedPanelsAtom, {});
    closeModal('doctor');
    closeModal('toolAtlas');
    closeRightDock('runs');
    closeRightDock('inspector');
  });
  cleanup();
});

describe('a dialog panel opened for the first time', () => {
  it('draws no loading dialog when its code arrives soon', async () => {
    render(<PanelDock host={host} />);
    useDialogClock();
    const drawn = await dialogsDrawnDuring(async () => {
      act(() => openPanel('templates'));
      act(() => { vi.advanceTimersByTime(JUST_BEFORE_THE_DIALOG_MS); });
      expect(screen.queryByRole('dialog')).toBeNull();
      // Real timers again, which drops the dialog's pending timer, so the code
      // may take as long as it likes from here.
      vi.useRealTimers();
      arriving.templates.arrive();
      await screen.findByRole('dialog', { name: 'Templates stand-in' }, { timeout: 30_000 });
    });
    expect(new Set(drawn)).toEqual(new Set(['Templates stand-in']));
  });

  it('says it is loading after 400 ms when its code does not arrive, and Escape closes it', () => {
    render(<PanelDock host={host} />);
    useDialogClock();
    act(() => openPanel('settings'));
    act(() => { vi.advanceTimersByTime(JUST_BEFORE_THE_DIALOG_MS); });
    expect(screen.queryByRole('dialog')).toBeNull();

    act(() => { vi.advanceTimersByTime(1); });
    const waiting = screen.getByRole('dialog', { name: 'Loading Settings...' });
    expect(waiting).toHaveAttribute('aria-modal', 'true');
    // The focus trap defers its first focus by a timer of zero.
    act(() => { vi.runOnlyPendingTimers(); });
    fireEvent.keyDown(document.activeElement ?? document.body, { key: 'Escape' });
    expect(store.get(openPanelsAtom)).toEqual([]);
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(document.querySelector('.modal-overlay')).toBeNull();
  });
});

describe('a registry modal opened for the first time', () => {
  it('draws no loading dialog when its code arrives soon', async () => {
    render(<ModalHost />);
    useDialogClock();
    const drawn = await dialogsDrawnDuring(async () => {
      act(() => openModal('doctor'));
      act(() => { vi.advanceTimersByTime(JUST_BEFORE_THE_DIALOG_MS); });
      expect(screen.queryByRole('dialog')).toBeNull();
      vi.useRealTimers();
      arriving.doctor.arrive();
      await screen.findByRole('dialog', { name: 'Doctor stand-in' }, { timeout: 30_000 });
    });
    expect(new Set(drawn)).toEqual(new Set(['Doctor stand-in']));
  });

  it('says it is loading after 400 ms when its code does not arrive, with its own Close', () => {
    render(<ModalHost />);
    useDialogClock();
    act(() => openModal('toolAtlas', { onAddNode: vi.fn() }));
    act(() => { vi.advanceTimersByTime(JUST_BEFORE_THE_DIALOG_MS); });
    expect(screen.queryByRole('dialog')).toBeNull();

    act(() => { vi.advanceTimersByTime(1); });
    const waiting = screen.getByRole('dialog', { name: 'Loading Tool Atlas…' });
    act(() => { vi.runOnlyPendingTimers(); });
    fireEvent.click(waiting.querySelector<HTMLElement>('.modal-footer .btn')!);
    expect(screen.queryByRole('dialog')).toBeNull();
  });
});

describe('the loading dialog', () => {
  it('is one component, with its one delay, for the modals and the panels', () => {
    const source = (path: string) => readFileSync(resolve(__dirname, path), 'utf8');
    for (const file of ['../features/modals/ModalHost.tsx', '../features/panels/PanelDock.tsx']) {
      const text = source(file);
      expect(text, file).toContain("components/ui/DelayedLoadingDialog'");
      expect(text, file).not.toMatch(/LOADING_DIALOG_DELAY_MS|setTimeout/);
    }
  });
});

describe('the right dock while its code loads', () => {
  const props = (): Omit<RightDockProps, 'dock' | 'assistantKept'> => ({
    runs: {} as RightDockProps['runs'],
    comments: {} as RightDockProps['comments'],
    workflow,
    applyWorkflow: vi.fn(),
    aiDrawerRef: vi.fn(),
  });
  function Dock() {
    const { rightDock } = useAtomValue(shellLayoutAtom);
    return <RightDock dock={rightDock} {...props()} />;
  }

  it.each(['runs', 'inspector'] as const)('has its %s frame at once, with nothing in it yet', id => {
    render(<Dock />);
    act(() => openRightDock(id));
    const frame = document.querySelector(`[data-dock="${id}"]`);
    expect(frame).not.toBeNull();
    expect(frame!.childNodes).toHaveLength(0);
    expect(frame!.matches(':empty')).toBe(true);
  });
});

describe('the stylesheet of the first-run card', () => {
  it('draws the empty frame of a dock the overlay mode lays over the canvas, in its box', () => {
    const css = readFileSync(resolve(__dirname, '../styles/ux/first-run.css'), 'utf8');
    const rule = /\.app-shell\.docks-overlay > \.right-dock:empty:not\(\[data-dock='ai'\]\)\s*\{([^}]*)\}/.exec(css.replace(/"/g, "'"));
    expect(rule, 'no rule for the empty dock in the overlay mode').not.toBeNull();
    expect(rule![1]).toMatch(/width:\s*var\(--right-panel-inset\)/);
    expect(rule![1]).toMatch(/background:\s*var\(--surface\)/);
    expect(rule![1]).toMatch(/border-left:\s*1px solid var\(--border\)/);
  });
});
