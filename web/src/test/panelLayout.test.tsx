import { act, fireEvent, render, screen } from '@testing-library/react';
import { Provider, createStore, getDefaultStore } from 'jotai';
import { useEffect, useState } from 'react';
import { afterEach, beforeEach, describe, expect, it, onTestFinished, vi } from 'vitest';
import WorkflowCanvas from '../components/canvas/WorkflowCanvas';
import BottomConsole from '../components/layout/BottomConsole';
import ConsolePanelSlot from '../components/layout/ConsolePanelSlot';
import {
  closePanel,
  openAIDrawer,
  openNodeSearch,
  openPanel,
  setFloatingPanel,
  setPanelWidth,
  showConsole,
  toggleComments,
  toggleConsole,
  toggleFloatingPanel,
  togglePanel,
  togglePanelSide,
  toggleRunsDrawer,
} from '../features/layout/layoutActions';
import { shellLayoutAtom } from '../features/layout/shellLayout';
import { closeModal, isModalOpen } from '../features/modals/modalRegistry';
import { takeNodeSearchTyping } from '../features/nodeSearch/typeahead';
import PanelDock from '../features/panels/PanelDock';
import type { PanelHostContext } from '../features/panels/panelRegistry';
import {
  aiDrawerWidthAtom,
  canvasChromeAtom,
  consoleOpenAtom,
  editorBoundsAtom,
  floatingPanelsAtom,
  focusModeAtom,
  openPanelsAtom,
  panelWidthsAtom,
  railTabAtom,
  rightDockedPanelsAtom,
  runsDrawerOpenAtom,
} from '../state/layoutAtoms';
import { nodeSearchFocusAtom, showCommentsAtom } from '../state/uiAtoms';
import { activateConsolePanel, consoleChromeFits, consoleHidesRailPanel, consolePanelLayout, fitDockedPanels, toggledRailPanel } from '../utils/panelLayout';
import { installTestCommands } from './helpers/commands';

// Stand-ins for two panels: one that keeps a draft and counts its mounts, one
// that shows itself as a dialog.
const environmentMounts = vi.hoisted(() => ({ count: 0 }));
vi.mock('../components/panels/EnvironmentPanel', async () => {
  const { useEffect: useMountEffect, useState: useDraft } = await import('react');
  function EnvironmentStandIn({ onClose }: { onClose: () => void }) {
    const [draft, setDraft] = useDraft('');
    useMountEffect(() => { environmentMounts.count += 1; }, []);
    return (
      <div className="rail-panel">
        <textarea aria-label="environment draft" value={draft} onChange={event => setDraft(event.target.value)} />
        <button type="button" onClick={onClose}>Close environment</button>
      </div>
    );
  }
  return { default: EnvironmentStandIn };
});
vi.mock('../components/panels/TemplatesPanel', () => ({
  default: ({ onClose }: { onClose: () => void }) => (
    <div role="dialog" aria-label="Templates"><button type="button" onClick={onClose}>Close templates</button></div>
  ),
}));

vi.mock('../api/client', () => ({
  apiGet: vi.fn().mockRejectedValue(new Error('offline')),
  apiGetText: vi.fn().mockRejectedValue(new Error('offline')),
  apiPost: vi.fn().mockRejectedValue(new Error('offline')),
}));

const store = getDefaultStore();

function resetLayout(width = 1224) {
  store.set(railTabAtom, null);
  store.set(openPanelsAtom, []);
  store.set(consoleOpenAtom, false);
  store.set(runsDrawerOpenAtom, false);
  store.set(showCommentsAtom, false);
  store.set(focusModeAtom, false);
  store.set(floatingPanelsAtom, {});
  store.set(rightDockedPanelsAtom, {});
  store.set(panelWidthsAtom, {});
  store.set(aiDrawerWidthAtom, 0);
  store.set(editorBoundsAtom, { width, height: 700, top: 76 });
  closeModal('ai');
  // Opening the Nodes panel starts keeping keystrokes for its search box.
  takeNodeSearchTyping();
}

describe('console allocation and retained panel presentation', () => {
  it.each([false, true])('reveals explicit panel intent without toggling retained state off (%s)', previous => {
    const close = vi.fn(); const setOpen = vi.fn();
    activateConsolePanel(true, setOpen, close, true);
    expect(close).toHaveBeenCalledOnce();
    expect(setOpen.mock.calls[0][0](previous)).toBe(true);
    setOpen.mockClear(); close.mockClear();
    activateConsolePanel(false, setOpen, close, true);
    expect(close).not.toHaveBeenCalled();
    expect(setOpen.mock.calls[0][0](previous)).toBe(!previous);
    setOpen.mockClear();
    activateConsolePanel(false, setOpen, close);
    expect(setOpen.mock.calls[0][0](previous)).toBe(true);
  });

  it('sends AI, history, comments and rail clicks to their commands', async () => {
    const { default: TopBar } = await import('../components/layout/TopBar');
    const { default: LeftRail } = await import('../components/layout/LeftRail');
    const { default: CollabBadge } = await import('../collab/CollabBadge');
    const { setLanguage } = await import('../i18n'); await setLanguage('en');
    const onComments = vi.fn();
    const commands = installTestCommands(); onTestFinished(commands.dispose);
    render(<>
      <TopBar validationValid validationErrors={[]} />
      <LeftRail />
      <CollabBadge enabled connected connecting={false} activeUsers={[]} currentWorkflowId="audit" followingUserId={null} onFollow={() => undefined} onOpenSettings={() => undefined} onCreateSession={() => undefined}
        onJoinSession={() => undefined} onLeaveSession={() => undefined} onToggleComments={onComments} />
    </>);
    fireEvent.click(screen.getByRole('button', { name: /Open AI assistant/ })); expect(commands.services.openAI).toHaveBeenCalledOnce();
    fireEvent.click(screen.getByRole('button', { name: 'Queue: 0' })); expect(commands.services.toggleRunsDrawer).toHaveBeenCalledOnce();
    expect(commands.services.toggleConsole).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Workspace (Ctrl+1)' })); expect(commands.services.togglePanel).toHaveBeenCalledExactlyOnceWith('data');
    // The layout decides what that toggle means: an open panel the console is hiding is revealed, not closed.
    expect(toggledRailPanel('data', 'data', true)).toBe('data');
    expect(toggledRailPanel('data', 'data', false)).toBeNull();
    expect(toggledRailPanel('nodes', 'data', false)).toBe('data');
    expect(toggledRailPanel(null, 'data', true)).toBe('data');
    fireEvent.click(screen.getByTitle('Collaboration: Connected'));
    fireEvent.click(screen.getByRole('button', { name: 'Comments' })); expect(onComments).toHaveBeenCalledOnce();
  });
  it.each([
    [1224, 372, 0, false, 852], [1224, 0, 372, false, 852],
    [1224, 372, 380, false, 472], [612, 372, 0, false, 240],
    [611, 372, 0, true, 611], [334, 312, 0, true, 334],
    [334, 0, 334, true, 334],
  ])('uses actual allocation at %ipx (%i left, %i right)', (width, left, right, exclusive, available) => {
    const result = consolePanelLayout(true, false, width as number, left as number, right as number);
    expect(result.exclusive).toBe(exclusive);
    expect(result.width).toBe(available);
    expect(result.leftInset).toBe(exclusive ? 0 : left);
    expect(result.rightInset).toBe(exclusive ? 0 : right);
  });

  it('preserves requested fitted allocations and restores them on close or focus mode', () => {
    const requests = [{ id: 'workspace', width: 340, side: 'left' as const }];
    const before = structuredClone(requests);
    const fitted = fitDockedPanels(requests, 334);
    const left = fitted[0].width + 32;
    expect(consolePanelLayout(true, false, 334, left, 0).exclusive).toBe(true);
    expect(consolePanelLayout(false, false, 334, left, 0).leftInset).toBe(left);
    expect(consolePanelLayout(true, true, 334, left, 0).exclusive).toBe(false);
    expect(requests).toEqual(before);
    expect(fitDockedPanels(requests, 334)).toEqual(fitted);
  });

  it('reveals an explicitly selected suspended desktop float even with ample normal console width', () => {
    const layout = consolePanelLayout(true, false, 1224, 0, 0);
    expect(layout.exclusive).toBe(false);
    const hidden = consoleHidesRailPanel(layout.exclusive, true, false, true);
    expect(hidden).toBe(true);
    const close = vi.fn(); const setOpen = vi.fn();
    activateConsolePanel(hidden, setOpen, close, true);
    expect(close).toHaveBeenCalledOnce(); expect(setOpen.mock.calls[0][0](true)).toBe(true);
    expect(consoleHidesRailPanel(false, true, false, false)).toBe(false);
    expect(consoleHidesRailPanel(false, false, false, true)).toBe(false);
    expect(consoleHidesRailPanel(false, true, true, true)).toBe(false);
  });

  it('keeps mounted unsent work and moves hidden focus to the console until the panel returns', () => {
    const mounted = vi.fn(); const unmounted = vi.fn();
    function Draft() {
      const [draft, setDraft] = useState('');
      useEffect(() => { mounted(); return unmounted; }, []);
      return <textarea aria-label="unsent draft" value={draft} onChange={event => setDraft(event.target.value)} />;
    }
    // The console comes after the panels, as in the shell, and is mounted only while open.
    function Harness({ open, width }: { open: boolean; width: number }) {
      const policy = consolePanelLayout(open, false, width, 372, 0);
      return <><ConsolePanelSlot suspended={policy.exclusive}><Draft /></ConsolePanelSlot>
        {open && <BottomConsole onClose={() => undefined} />}</>;
    }
    const view = render(<Harness open width={1224} />);
    const draft = screen.getByRole('textbox', { name: 'unsent draft' });
    fireEvent.change(draft, { target: { value: 'keep unsent work' } }); draft.focus();
    expect(draft).toHaveFocus();
    act(() => view.rerender(<Harness open width={334} />));
    const slot = view.container.querySelector('.console-panel-slot')!;
    expect(slot).toHaveAttribute('inert'); expect(slot).toHaveAttribute('aria-hidden', 'true');
    expect(screen.queryByRole('textbox', { name: 'unsent draft' })).toBeNull();
    expect(draft).toHaveValue('keep unsent work');
    expect(view.container.querySelector('.bottom-console')).toHaveFocus();
    act(() => view.rerender(<Harness open={false} width={334} />));
    expect(screen.getByRole('textbox', { name: 'unsent draft' })).toBe(draft);
    expect(draft).toHaveValue('keep unsent work');

    // The console opening on a narrow canvas: it mounts in the same commit as
    // the panel steps aside, and still receives the focus.
    draft.focus();
    act(() => view.rerender(<Harness open width={334} />));
    expect(view.container.querySelector('.bottom-console')).toHaveFocus();
    expect(mounted).toHaveBeenCalledOnce(); expect(unmounted).not.toHaveBeenCalled();
  });

  it('keeps in view the canvas controls the canvas registers, also ones that appear while the console is open', () => {
    // jsdom lays nothing out: an element is as tall as its inline style says.
    vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (this: HTMLElement) {
      const height = parseFloat(this.style.height) || 0;
      return { x: 0, y: 0, top: 0, left: 0, right: 0, bottom: height, width: 0, height, toJSON: () => ({}) } as DOMRect;
    });
    onTestFinished(() => { vi.restoreAllMocks(); });
    const fresh = createStore();
    const onFits = vi.fn();
    render(<Provider store={fresh}><BottomConsole canvasHeight={700} onClose={() => undefined} onChromeFitsChange={onFits} /></Provider>);
    expect(onFits).toHaveBeenLastCalledWith(true);

    // A tall minimap switched on while the console is open no longer fits above it.
    const minimap = document.createElement('div');
    minimap.style.height = '420px';
    act(() => fresh.set(canvasChromeAtom, [minimap]));
    expect(onFits).toHaveBeenLastCalledWith(false);
    act(() => fresh.set(canvasChromeAtom, []));
    expect(onFits).toHaveBeenLastCalledWith(true);
  });

  it('has the canvas register its zoom controls and minimap as they come and go', async () => {
    const fresh = createStore();
    const canvas = (showMinimap: boolean) => (
      <Provider store={fresh}>
        <WorkflowCanvas nodes={[]} edges={[]} objectInfo={{}} workflowId="chrome" workflowName="Chrome"
          onNodesChange={vi.fn()} onEdgesChange={vi.fn()} onPushHistory={vi.fn()} snapToGrid={false} showMinimap={showMinimap} />
      </Provider>
    );
    const classes = () => fresh.get(canvasChromeAtom).map(element => element.classList.contains('react-flow__minimap') ? 'minimap' : 'controls');
    const view = render(canvas(false));
    expect(classes()).toEqual(['controls']);

    act(() => view.rerender(canvas(true)));
    expect(classes()).toEqual(['controls', 'minimap']);
    expect(fresh.get(canvasChromeAtom).every(element => element.isConnected)).toBe(true);

    view.unmount();
    expect(fresh.get(canvasChromeAtom)).toEqual([]);
  });

  it('hides unfittable bottom chrome when a tall console leaves too little canvas, and restores after resize', () => {
    expect(consoleChromeFits(644, 280, 150)).toBe(true);
    expect(consoleChromeFits(644, 510, 150)).toBe(false);
    expect(consoleChromeFits(360, 360, 150)).toBe(false);
    expect(consoleChromeFits(644, 280, 400)).toBe(false);
    expect(consoleChromeFits(644, 200, 400)).toBe(true);
  });
});

const requests = [
  { id: 'workspace', width: 340, side: 'left' as const },
  { id: 'nodes', width: 340, side: 'left' as const },
  { id: 'environment', width: 340, side: 'right' as const },
];

describe('dock panel fitting', () => {
  it('keeps all panels side by side when the viewport has room', () => {
    expect(fitDockedPanels(requests, 1600)).toEqual([
      { ...requests[0], offset: 0 }, { ...requests[1], offset: 372 }, { ...requests[2], offset: 0 },
    ]);
  });
  it('collapses older panels while keeping the latest panels inside a laptop canvas', () => {
    const result = fitDockedPanels(requests, 968);
    expect(result.map(panel => panel.id)).toEqual(['nodes', 'environment']);
    expect(result.reduce((sum, panel) => sum + panel.width, 0)).toBeLessThanOrEqual(968 - 240);
  });
  it('reserves the drawer area before positioning a right dock', () => {
    const result = fitDockedPanels(requests, 1384, 760);
    expect(result).toEqual([{ ...requests[2], offset: 760 }]);
  });
  it.each([334, 200])('keeps the latest panel and its controls inside a narrow %spx canvas', width => {
    const result = fitDockedPanels(requests, width);
    expect(result).toHaveLength(1);
    expect(result[0].id).toBe('environment');
    expect(result[0].width + result[0].offset).toBeLessThanOrEqual(width);
  });
  it('collapses docks while a drawer fills the canvas', () => {
    expect(fitDockedPanels(requests, 334, 334)).toEqual([]);
  });
});

describe('layout actions', () => {
  beforeEach(() => resetLayout());
  afterEach(() => resetLayout());

  it('opens panels beside each other, lights the newest, and closes an open dialog panel', () => {
    openPanel('data');
    openPanel('nodes');
    expect(store.get(openPanelsAtom)).toEqual(['data', 'nodes']);
    expect(store.get(railTabAtom)).toBe('nodes');

    openPanel('settings');
    expect(store.get(openPanelsAtom)).toEqual(['data', 'nodes', 'settings']);
    openPanel('environments');
    expect(store.get(openPanelsAtom)).toEqual(['data', 'nodes', 'environments']);
    expect(store.get(railTabAtom)).toBe('environments');

    // Reopening moves a panel to the end: it is the most recently used.
    openPanel('data');
    expect(store.get(openPanelsAtom)).toEqual(['nodes', 'environments', 'data']);

    closePanel('nodes');
    expect(store.get(openPanelsAtom)).toEqual(['environments', 'data']);
    expect(store.get(railTabAtom)).toBe('data');
    closePanel('data');
    expect(store.get(railTabAtom)).toBeNull();
  });

  it('closes a lit panel from its rail button and reopens an unlit open one', () => {
    togglePanel('data');
    togglePanel('nodes');
    togglePanel('nodes');
    expect(store.get(openPanelsAtom)).toEqual(['data']);
    expect(store.get(railTabAtom)).toBeNull();

    togglePanel('data');
    expect(store.get(openPanelsAtom)).toEqual(['data']);
    expect(store.get(railTabAtom)).toBe('data');
    togglePanel('data');
    expect(store.get(openPanelsAtom)).toEqual([]);
  });

  it('keeps the rail and the panels as they are when the console opens and closes', () => {
    openPanel('nodes');
    toggleConsole();
    expect(store.get(consoleOpenAtom)).toBe(true);
    expect(store.get(railTabAtom)).toBe('nodes');

    toggleConsole();
    expect(store.get(consoleOpenAtom)).toBe(false);
    expect(store.get(openPanelsAtom)).toEqual(['nodes']);
    expect(store.get(railTabAtom)).toBe('nodes');
  });

  it('reveals a panel the console is covering instead of closing it, and closes the console for it', () => {
    resetLayout(334);
    openPanel('data');
    showConsole();
    // Too narrow for both: the console takes the canvas and the panel steps aside.
    expect(store.get(shellLayoutAtom).console.exclusive).toBe(true);

    togglePanel('data');
    expect(store.get(consoleOpenAtom)).toBe(false);
    expect(store.get(openPanelsAtom)).toEqual(['data']);
    expect(store.get(railTabAtom)).toBe('data');
  });

  it('closes the console for a floating panel it would cover', () => {
    openPanel('data');
    toggleFloatingPanel('data');
    showConsole();
    expect(store.get(shellLayoutAtom).floating).toEqual(['data']);

    togglePanel('data');
    expect(store.get(consoleOpenAtom)).toBe(false);
    expect(store.get(railTabAtom)).toBe('data');
  });

  it('shows a drawer instead of toggling it while the console has the canvas, then toggles it', () => {
    resetLayout(200);
    showConsole();
    expect(store.get(shellLayoutAtom).console.exclusive).toBe(true);
    toggleRunsDrawer();
    expect(store.get(consoleOpenAtom)).toBe(false);
    expect(store.get(runsDrawerOpenAtom)).toBe(true);
    toggleRunsDrawer();
    expect(store.get(runsDrawerOpenAtom)).toBe(false);

    showConsole();
    toggleComments();
    expect(store.get(consoleOpenAtom)).toBe(false);
    expect(store.get(showCommentsAtom)).toBe(true);

    showConsole();
    openAIDrawer();
    expect(store.get(consoleOpenAtom)).toBe(false);
    expect(isModalOpen('ai')).toBe(true);
    // Asking again keeps it open: the AI drawer is opened, not toggled.
    openAIDrawer();
    expect(isModalOpen('ai')).toBe(true);
  });

  it('opens the Nodes panel and asks it for the search caret every time', () => {
    const before = store.get(nodeSearchFocusAtom);
    openNodeSearch();
    openNodeSearch();
    expect(store.get(openPanelsAtom)).toEqual(['nodes']);
    expect(store.get(railTabAtom)).toBe('nodes');
    expect(store.get(nodeSearchFocusAtom)).toBe(before + 2);
  });

  it('docks dialog panels nowhere, floats and moves panels, and keeps widths in bounds, all stored', () => {
    openPanel('data');
    openPanel('nodes');
    openPanel('templates');
    expect(store.get(shellLayoutAtom).dialogs).toEqual(['templates']);
    expect(store.get(shellLayoutAtom).docked.map(panel => panel.id)).toEqual(['data', 'nodes']);

    setPanelWidth('data', 9000);
    setPanelWidth('nodes', 12);
    expect(store.get(panelWidthsAtom)).toEqual({ data: 620, nodes: 280 });
    expect(JSON.parse(localStorage.getItem('bionodulo.panel.widths')!)).toEqual({ data: 620, nodes: 280 });

    togglePanelSide('nodes');
    expect(store.get(shellLayoutAtom).docked.find(panel => panel.id === 'nodes')?.side).toBe('right');
    expect(JSON.parse(localStorage.getItem('bionodulo.panel.rightDocked')!)).toEqual({ nodes: true });
    togglePanelSide('nodes');
    expect(store.get(rightDockedPanelsAtom)).toEqual({});

    // Floating cascades by the panel's place among the open ones.
    toggleFloatingPanel('nodes');
    expect(store.get(floatingPanelsAtom)).toEqual({ nodes: { x: 108, y: 96 } });
    expect(store.get(shellLayoutAtom).floating).toEqual(['nodes']);
    expect(store.get(shellLayoutAtom).docked.map(panel => panel.id)).toEqual(['data']);
    setFloatingPanel('nodes', { x: -50, y: 99999 });
    expect(store.get(floatingPanelsAtom).nodes).toEqual({ x: 12, y: window.innerHeight - 180 });
    toggleFloatingPanel('nodes');
    expect(store.get(floatingPanelsAtom)).toEqual({});
  });

  it('reads the stored layout, dropping entries that do not parse', () => {
    localStorage.setItem('bionodulo.panel.widths', JSON.stringify({ data: 400, nodes: 'wide' }));
    localStorage.setItem('bionodulo.panel.rightDocked', JSON.stringify({ data: true, nodes: 0 }));
    localStorage.setItem('bionodulo.panel.floats', JSON.stringify({ data: { x: 1, y: 2 }, nodes: { x: 'a' } }));
    const mounted = (atoms: Parameters<ReturnType<typeof createStore>['sub']>[0][]) => {
      const fresh = createStore();
      for (const stored of atoms) onTestFinished(fresh.sub(stored, () => undefined));
      return fresh;
    };
    const fresh = mounted([panelWidthsAtom, rightDockedPanelsAtom, floatingPanelsAtom]);
    expect(fresh.get(panelWidthsAtom)).toEqual({ data: 400 });
    expect(fresh.get(rightDockedPanelsAtom)).toEqual({ data: true });
    expect(fresh.get(floatingPanelsAtom)).toEqual({ data: { x: 1, y: 2 } });

    localStorage.setItem('bionodulo.panel.widths', '{not json');
    expect(mounted([panelWidthsAtom]).get(panelWidthsAtom)).toEqual({});
  });
});

describe('the panel dock', () => {
  const host = {} as PanelHostContext;
  beforeEach(async () => {
    resetLayout();
    environmentMounts.count = 0;
    const { setLanguage } = await import('../i18n'); await setLanguage('en');
  });
  afterEach(() => resetLayout());

  it('frames an open panel, and keeps it mounted as it moves between the sides and floats', async () => {
    const { container } = render(<PanelDock host={host} />);
    act(() => openPanel('environments'));
    const draft = await screen.findByRole('textbox', { name: 'environment draft' });
    fireEvent.change(draft, { target: { value: 'pinned packages' } });
    const frame = () => container.querySelector<HTMLElement>('.rail-panel-wrap')!;
    expect(frame()).toHaveStyle({ left: '0px', width: '340px' });

    fireEvent.click(screen.getByRole('button', { name: 'Move panel to right side' }));
    expect(frame()).toHaveClass('docked-right');
    fireEvent.click(screen.getByTitle('Float panel'));
    expect(frame()).toHaveClass('floating');
    fireEvent.click(screen.getByTitle('Dock panel'));
    expect(frame()).not.toHaveClass('floating');

    expect(screen.getByRole('textbox', { name: 'environment draft' })).toHaveValue('pinned packages');
    expect(environmentMounts.count).toBe(1);

    // The resize handle steps the width with the arrow keys.
    fireEvent.keyDown(screen.getByRole('separator', { name: 'Resize Environment panel' }), { key: 'ArrowLeft' });
    expect(store.get(panelWidthsAtom)).toEqual({ environments: 356 });

    fireEvent.click(screen.getByRole('button', { name: 'Close environment' }));
    expect(store.get(openPanelsAtom)).toEqual([]);
    expect(container.querySelector('.rail-panel-wrap')).toBeNull();
  });

  it('shows a dialog panel without a dock frame and closes it from the dialog', async () => {
    const { container } = render(<PanelDock host={host} />);
    act(() => openPanel('templates'));
    expect(await screen.findByRole('dialog', { name: 'Templates' })).toBeInTheDocument();
    expect(container.querySelector('.rail-panel-wrap')).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: 'Close templates' }));
    expect(store.get(openPanelsAtom)).toEqual([]);
  });

  it('suspends a floating panel while the console is open, keeping it mounted', async () => {
    const { container } = render(<PanelDock host={host} />);
    act(() => { openPanel('environments'); toggleFloatingPanel('environments'); });
    await screen.findByRole('textbox', { name: 'environment draft' });
    act(() => showConsole());
    expect(container.querySelector('.console-panel-slot')).toHaveAttribute('inert');
    act(() => toggleConsole());
    expect(container.querySelector('.console-panel-slot')).not.toHaveAttribute('inert');
    expect(environmentMounts.count).toBe(1);
  });
});
