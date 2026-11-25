import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { createStore, getDefaultStore, useAtomValue } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, onTestFinished, vi } from 'vitest';
import { apiGet, apiPost } from '../api/client';
import LeftRail from '../components/layout/LeftRail';
import { RightDock, type RightDockProps } from '../components/layout/EditorShell';
import {
  DOCK_MIN_WINDOW_WIDTH,
  IDLE_ASSISTANT_REPLY,
  MIN_CANVAS_WIDTH,
  PANEL_MAX_WIDTH,
  PANEL_MIN_WIDTH,
  aiDrawerOpenAtom,
  assistantKeptAtom,
  assistantReplyAtom,
  dockLayout,
  rightDockAtom,
  runsDrawerOpenAtom,
  type DockRequest,
} from '../features/layout/dockLayout';
import {
  closePanel,
  closeRightDock,
  openNodeSearch,
  openPanel,
  openRightDock,
  setFloatingPanel,
  setPanelSide,
  setPanelWidth,
  setRunsDrawerOpen,
  showConsole,
  toggleAIDrawer,
  toggleComments,
  toggleConsole,
  toggleFloatingPanel,
  togglePanel,
  togglePanelSide,
  toggleRunsDrawer,
} from '../features/layout/layoutActions';
import { assistantMarkAtom, shellLayoutAtom } from '../features/layout/shellLayout';
import { useShellLayout } from '../features/layout/useShellLayout';
import { takeNodeSearchTyping } from '../features/nodeSearch/typeahead';
import PanelDock from '../features/panels/PanelDock';
import type { PanelHostContext } from '../features/panels/panelRegistry';
import { setLanguage } from '../i18n';
import { setSetting } from '../settings/store';
import {
  aiDrawerWidthAtom,
  consoleOpenAtom,
  editorBoundsAtom,
  floatingPanelsAtom,
  focusModeAtom,
  lastDockSideAtom,
  openPanelsAtom,
  panelWidthsAtom,
  railPinnedAtom,
  rightDockedPanelsAtom,
} from '../state/layoutAtoms';
import { nodeSearchFocusAtom } from '../state/uiAtoms';
import type { Workflow } from '../types';
import { installTestCommands } from './helpers/commands';

// Stand-ins for the panels and drawers the docks hold: one that keeps a draft
// and counts its mounts (the real Environment panel takes its place for the
// test that sets `realEnvironmentPanel.on`), one that shows itself as a
// dialog, one whose code never arrives, and the right side's three.
const environmentMounts = vi.hoisted(() => ({ count: 0 }));
const realEnvironmentPanel = vi.hoisted(() => ({ on: false }));
vi.mock('../components/panels/EnvironmentPanel', async importOriginal => {
  const { useEffect, useState } = await import('react');
  const { default: EnvironmentPanel } = await importOriginal<typeof import('../components/panels/EnvironmentPanel')>();
  function EnvironmentStandIn({ onClose }: { onClose: () => void }) {
    const [draft, setDraft] = useState('');
    useEffect(() => { environmentMounts.count += 1; }, []);
    return (
      <div className="rail-panel">
        <textarea aria-label="environment draft" value={draft} onChange={event => setDraft(event.target.value)} />
        <input
          aria-label="environment filter"
          onKeyDown={event => { if (event.key === 'Escape') event.preventDefault(); }}
        />
        <button type="button" onClick={onClose}>Close environment</button>
      </div>
    );
  }
  return {
    default: (props: { onClose: () => void }) => (realEnvironmentPanel.on ? <EnvironmentPanel {...props} /> : <EnvironmentStandIn {...props} />),
  };
});
vi.mock('../components/panels/RuntimeArtifactsPanel', () => ({
  default: () => <div className="rail-panel"><button type="button">Refresh artifacts</button></div>,
}));
vi.mock('../components/panels/TemplatesPanel', () => ({
  default: ({ onClose }: { onClose: () => void }) => (
    <div role="dialog" aria-label="Templates"><button type="button" onClick={onClose}>Close templates</button></div>
  ),
}));
vi.mock('../components/panels/SettingsPanel', () => new Promise(() => undefined));
vi.mock('../components/layout/RunsDrawer', () => ({
  default: ({ onClose }: { onClose: () => void }) => (
    <aside className="runs-drawer" aria-label="Runs"><input aria-label="Filter runs" /><button type="button" onClick={onClose}>Close runs</button></aside>
  ),
}));
const aiDrawer = vi.hoisted(() => ({ width: 520 }));
vi.mock('../components/modals/AIWorkflowModal', async () => {
  const { createElement } = await import('react');
  return {
    default: ({ drawerRef, presentationHidden }: { drawerRef?: (element: HTMLElement | null) => void; presentationHidden?: boolean }) =>
      createElement('div', {
        className: 'ai-drawer', ref: drawerRef, 'aria-label': 'AI stand-in', 'data-hidden': String(Boolean(presentationHidden)),
        style: { width: `${aiDrawer.width}px` },
      }, createElement('textarea', { 'aria-label': 'AI draft' })),
  };
});
vi.mock('../collab/CommentsPanel', () => ({
  default: ({ onClose }: { onClose: () => void }) => (
    <div className="comments-drawer" aria-label="Comments"><button type="button" onClick={onClose}>Close comments</button></div>
  ),
}));

vi.mock('../api/client', () => ({
  ApiError: class ApiError extends Error {},
  apiDelete: vi.fn().mockRejectedValue(new Error('offline')),
  apiGet: vi.fn().mockRejectedValue(new Error('offline')),
  apiGetText: vi.fn().mockRejectedValue(new Error('offline')),
  apiPost: vi.fn().mockRejectedValue(new Error('offline')),
}));

const store = getDefaultStore();
const RAIL = 64;

/** A window `windowWidth` wide; the canvas is what the rail leaves of it until something measures it. */
function resetLayout(windowWidth = 1440) {
  store.set(openPanelsAtom, []);
  store.set(rightDockAtom, null);
  store.set(assistantKeptAtom, false);
  store.set(assistantReplyAtom, IDLE_ASSISTANT_REPLY);
  store.set(lastDockSideAtom, 'left');
  store.set(consoleOpenAtom, false);
  store.set(focusModeAtom, false);
  store.set(floatingPanelsAtom, {});
  store.set(rightDockedPanelsAtom, {});
  store.set(panelWidthsAtom, {});
  store.set(aiDrawerWidthAtom, 0);
  store.set(editorBoundsAtom, { windowWidth, width: windowWidth - RAIL, height: 700 });
  // Opening the Nodes panel starts keeping keystrokes for its search box.
  takeNodeSearchTyping();
}

/** A window of another width, keeping what is open. */
function resetLayoutWidth(windowWidth: number) {
  store.set(editorBoundsAtom, { windowWidth, width: windowWidth - RAIL, height: 700 });
}

const panel = (width: number): DockRequest => ({ width, min: PANEL_MIN_WIDTH, max: PANEL_MAX_WIDTH });
const drawer = (width: number): DockRequest => ({ width, min: width, max: width });
/** The assistant asks for its drawer's width and can be narrowed to 320 px. */
const assistant = (width: number): DockRequest => ({ width, min: 320, max: Number.POSITIVE_INFINITY });

describe('dockLayout', () => {
  const at = (windowWidth: number, left: DockRequest | null, right: DockRequest | null, lastOpened: 'left' | 'right' = 'left') =>
    dockLayout({ windowWidth, mainWidth: windowWidth - RAIL, left, right, lastOpened });

  it('docks beside the canvas from 1100 px of window width, and lies over it below that', () => {
    expect(DOCK_MIN_WINDOW_WIDTH).toBe(1100);
    expect(at(1440, panel(340), null).mode).toBe('docked');
    expect(at(1100, panel(340), null).mode).toBe('docked');
    expect(at(1099, panel(340), null).mode).toBe('overlay');
    expect(at(1024, null, drawer(380)).mode).toBe('overlay');
  });

  it('gives one side the width it asks for, within the panel limits and the window', () => {
    expect(at(1440, panel(340), null)).toEqual({ mode: 'docked', left: { width: 340, max: 620, collapsed: false }, right: null });
    expect(at(1440, null, drawer(380)).right).toEqual({ width: 380, max: 380, collapsed: false });
    expect(at(1440, panel(9000), null).left?.width).toBe(620);
    expect(at(1440, panel(10), null).left?.width).toBe(280);
    // A narrow window: the panel keeps its least width before it keeps the canvas's minimum...
    expect(at(800, panel(340), null).left).toEqual({ width: 280, max: 280, collapsed: false });
    // ...and never more than there is.
    expect(at(300, panel(340), null).left?.width).toBe(300 - RAIL);
  });

  it('shows both sides while 480 px of canvas are left between them', () => {
    expect(MIN_CANVAS_WIDTH).toBe(480);
    expect(at(1440, panel(340), drawer(380))).toEqual({
      mode: 'docked', left: { width: 340, max: 516, collapsed: false }, right: { width: 380, max: 380, collapsed: false },
    });
    // 1204: 1140 beside the rail = 280 + 380 + 480.
    expect(at(1204, panel(340), drawer(380))).toEqual({
      mode: 'docked', left: { width: 280, max: 280, collapsed: false }, right: { width: 380, max: 380, collapsed: false },
    });
    expect(at(1203, panel(340), drawer(380)).right?.collapsed).toBe(true);
  });

  it('narrows a panel before it hides a side', () => {
    // 1216 beside the rail: 1216 - 480 - 380 leaves the panel 356 of the 500 it asked for.
    expect(at(1280, panel(500), drawer(380), 'right').left).toEqual({ width: 356, max: 356, collapsed: false });
    expect(at(1280, panel(500), drawer(380), 'left').left).toEqual({ width: 356, max: 356, collapsed: false });
    // Two rail panels share: the one opened last gets what it asks for first.
    expect(at(1280, panel(500), panel(500), 'left')).toMatchObject({ left: { width: 456 }, right: { width: 280, collapsed: false } });
    expect(at(1280, panel(500), panel(500), 'right')).toMatchObject({ left: { width: 280, collapsed: false }, right: { width: 456 } });
  });

  it('keeps the side opened last when both do not fit, and hides the other without closing it', () => {
    // 1024 holds one of Nodes and Runs beside 480 px of canvas: the one opened last.
    expect(at(1024, panel(340), drawer(380), 'right')).toEqual({
      mode: 'overlay', left: { width: 340, max: 480, collapsed: true }, right: { width: 380, max: 380, collapsed: false },
    });
    expect(at(1024, panel(340), drawer(380), 'left')).toEqual({
      mode: 'overlay', left: { width: 340, max: 480, collapsed: false }, right: { width: 380, max: 380, collapsed: true },
    });
  });

  it('never lets the assistant take the canvas below its minimum, beside a panel or alone', () => {
    // Widened to 1536 px in a 1920 px window, then the window is 1200 px wide.
    expect(at(1200, null, assistant(1536)).right).toEqual({ width: 656, max: 656, collapsed: false });
    // Opened last, it narrows the panel to its least; opened first, it is narrowed to what the panel leaves.
    expect(at(1200, panel(340), assistant(1536), 'right')).toMatchObject({
      left: { width: 280, collapsed: false }, right: { width: 376, max: 376, collapsed: false },
    });
    expect(at(1200, panel(340), assistant(1536), 'left')).toMatchObject({
      left: { width: 336, collapsed: false }, right: { width: 320, max: 320, collapsed: false },
    });
    // How wide it may get does not depend on how wide it is.
    for (const width of [320, 500, 900]) {
      expect(at(1440, panel(340), assistant(width), 'right').right?.max).toBe(616);
      expect(at(1440, panel(340), assistant(width), 'left').right?.max).toBe(556);
    }
  });

  it('leaves the canvas 480 px for every pair of sides in every window that docks or covers', () => {
    const lefts = [panel(280), panel(340), panel(620)];
    const rights = [drawer(380), drawer(320), panel(500), assistant(320), assistant(1536)];
    for (let windowWidth = 1024; windowWidth <= 1920; windowWidth += 8) {
      const mainWidth = windowWidth - RAIL;
      for (const left of lefts) for (const right of rights) for (const lastOpened of ['left', 'right'] as const) {
        const { left: l, right: r } = at(windowWidth, left, right, lastOpened);
        const shown = [l, r].filter(side => side && !side.collapsed).reduce((sum, side) => sum + side!.width, 0);
        expect(mainWidth - shown, `${windowWidth} ${JSON.stringify([left, right, lastOpened])}`).toBeGreaterThanOrEqual(MIN_CANVAS_WIDTH);
        for (const side of [l, r]) if (side) expect(side.width).toBeLessThanOrEqual(side.max);
      }
    }
  });
});

describe('the right side has one owner', () => {
  beforeEach(() => resetLayout());
  afterEach(() => resetLayout());

  it('opening Runs closes the AI assistant, and the reverse', () => {
    toggleAIDrawer();
    expect(store.get(rightDockAtom)).toBe('ai');
    expect(store.get(aiDrawerOpenAtom)).toBe(true);
    expect(store.get(runsDrawerOpenAtom)).toBe(false);

    toggleRunsDrawer();
    expect(store.get(rightDockAtom)).toBe('runs');
    expect(store.get(runsDrawerOpenAtom)).toBe(true);
    expect(store.get(aiDrawerOpenAtom)).toBe(false);

    toggleAIDrawer();
    expect(store.get(rightDockAtom)).toBe('ai');
    expect(store.get(runsDrawerOpenAtom)).toBe(false);
  });

  it('makes the AI button, the Runs button and the comments toggles', () => {
    toggleAIDrawer();
    toggleAIDrawer();
    expect(store.get(rightDockAtom)).toBeNull();

    toggleRunsDrawer();
    toggleRunsDrawer();
    expect(store.get(rightDockAtom)).toBeNull();

    toggleComments();
    expect(store.get(rightDockAtom)).toBe('comments');
    toggleRunsDrawer();
    expect(store.get(rightDockAtom)).toBe('runs');
    toggleComments();
    toggleComments();
    expect(store.get(rightDockAtom)).toBeNull();
  });

  it('closes only what it is asked to close', () => {
    setRunsDrawerOpen(true);
    closeRightDock('comments');
    closeRightDock('ai');
    expect(store.get(rightDockAtom)).toBe('runs');
    setRunsDrawerOpen(false);
    expect(store.get(rightDockAtom)).toBeNull();
  });

  it('gives the right side to a rail panel docked there, and takes it back', () => {
    setPanelSide('environments', 'right');
    openRightDock('runs');
    openPanel('environments');
    expect(store.get(rightDockAtom)).toBeNull();
    expect(store.get(openPanelsAtom)).toEqual(['environments']);

    openRightDock('ai');
    expect(store.get(openPanelsAtom)).toEqual([]);
    expect(store.get(rightDockAtom)).toBe('ai');

    // Moving an open panel to the right takes the side as opening it there does.
    setPanelSide('environments', 'left');
    openPanel('environments');
    expect(store.get(rightDockAtom)).toBe('ai');
    togglePanelSide('environments');
    expect(store.get(rightDockAtom)).toBeNull();
    expect(store.get(shellLayoutAtom).panels).toEqual([{ id: 'environments', placement: 'right', width: 340, max: 620, collapsed: false }]);
  });

  it('brings back a right side that is out of sight instead of closing it', () => {
    resetLayout(800);
    openRightDock('runs');
    openPanel('data');
    // 736 beside the rail holds one of them: the panel opened last stays.
    expect(store.get(shellLayoutAtom).rightDock).toEqual({ id: 'runs', collapsed: true });
    expect(store.get(shellLayoutAtom).panels[0]).toMatchObject({ id: 'data', collapsed: false });

    toggleRunsDrawer();
    expect(store.get(rightDockAtom)).toBe('runs');
    expect(store.get(shellLayoutAtom).rightDock).toEqual({ id: 'runs', collapsed: false });
    expect(store.get(shellLayoutAtom).panels[0]).toMatchObject({ id: 'data', collapsed: true });
    expect(store.get(openPanelsAtom)).toEqual(['data']);

    // The same for the panel's rail button.
    togglePanel('data');
    expect(store.get(openPanelsAtom)).toEqual(['data']);
    expect(store.get(shellLayoutAtom).panels[0]).toMatchObject({ id: 'data', collapsed: false });
    togglePanel('data');
    expect(store.get(openPanelsAtom)).toEqual([]);
    expect(store.get(shellLayoutAtom).rightDock).toEqual({ id: 'runs', collapsed: false });
  });

  it('takes no width for an assistant that has no drawer on screen', () => {
    openRightDock('ai');
    // Its code is loading, or it is popped out to a window.
    expect(store.get(shellLayoutAtom).rightDock).toEqual({ id: 'ai', collapsed: false });
    resetLayout(1024);
    openRightDock('ai');
    expect(store.get(shellLayoutAtom).insets).toEqual({ left: 0, right: 0 });
    store.set(aiDrawerWidthAtom, 420);
    expect(store.get(shellLayoutAtom).insets).toEqual({ left: 0, right: 420 });
    // A drawer wider than the canvas's minimum leaves is counted at the most it may take.
    store.set(aiDrawerWidthAtom, 520);
    expect(store.get(shellLayoutAtom).insets).toEqual({ left: 0, right: 480 });
  });
});

describe('an assistant that something else replaced', () => {
  beforeEach(() => resetLayout());
  afterEach(() => resetLayout());

  /** Every way the right side can change hands while the assistant is shown. */
  const replacements: Array<[string, () => void]> = [
    ['the Runs button', () => toggleRunsDrawer()],
    ['a run that opens Runs, "Show results" or the MCP host', () => setRunsDrawerOpen(true)],
    ['the comments button', () => toggleComments()],
    ['the comments opened from the collaboration menu', () => openRightDock('comments')],
    ['a rail panel docked on the right', () => { setPanelSide('environments', 'right'); openPanel('environments'); }],
    ['an open panel moved to the right', () => { openPanel('environments'); togglePanelSide('environments'); }],
    ['a floating panel docked on the right', () => {
      setPanelSide('environments', 'right');
      openPanel('environments');
      setFloatingPanel('environments', { x: 100, y: 100 });
      openRightDock('ai');
      setFloatingPanel('environments', null);
    }],
  ];

  it.each(replacements)('is kept, out of sight, when %s takes the right side', (_path, replace) => {
    openRightDock('ai');
    replace();
    expect(store.get(rightDockAtom)).not.toBe('ai');
    expect(store.get(assistantKeptAtom)).toBe(true);
    expect(store.get(shellLayoutAtom).assistantKept).toBe(true);
    expect(store.get(aiDrawerOpenAtom)).toBe(false);
  });

  it('takes no column, and stays kept when the other occupant closes, until the AI button shows it', () => {
    openRightDock('ai');
    store.set(aiDrawerWidthAtom, 520);
    resetLayoutWidth(1024);
    toggleRunsDrawer();
    // Only the Runs panel covers the canvas.
    expect(store.get(shellLayoutAtom).insets).toEqual({ left: 0, right: 380 });
    toggleRunsDrawer();
    expect(store.get(rightDockAtom)).toBeNull();
    expect(store.get(shellLayoutAtom)).toMatchObject({ rightDock: null, assistantKept: true, insets: { left: 0, right: 0 } });

    toggleAIDrawer();
    expect(store.get(rightDockAtom)).toBe('ai');
    expect(store.get(assistantKeptAtom)).toBe(false);
    expect(store.get(shellLayoutAtom)).toMatchObject({ rightDock: { id: 'ai', collapsed: false }, assistantKept: false });
  });

  it('is not kept when the assistant is closed on purpose, or when nothing replaced it', () => {
    openRightDock('ai');
    toggleAIDrawer();
    expect(store.get(assistantKeptAtom)).toBe(false);

    openRightDock('runs');
    expect(store.get(assistantKeptAtom)).toBe(false);
    // A panel on the left leaves the right side alone.
    openRightDock('ai');
    openPanel('data');
    expect(store.get(rightDockAtom)).toBe('ai');
    expect(store.get(assistantKeptAtom)).toBe(false);

    // Kept behind Runs, then closed from its own close button once shown again.
    openRightDock('runs');
    openRightDock('ai');
    closeRightDock('ai');
    expect(store.get(assistantKeptAtom)).toBe(false);
    expect(store.get(rightDockAtom)).toBeNull();
  });

  it('is never kept while the right side shows it', () => {
    const paths = [
      () => openRightDock('ai'), () => openRightDock('runs'), () => openRightDock('comments'), () => toggleAIDrawer(),
      () => toggleRunsDrawer(), () => closeRightDock('runs'), () => closeRightDock('ai'),
      () => { setPanelSide('data', 'right'); openPanel('data'); }, () => closePanel('data'),
    ];
    for (let step = 0; step < 60; step += 1) {
      paths[(step * 7 + 3) % paths.length]();
      const layout = store.get(shellLayoutAtom);
      expect(layout.assistantKept && layout.rightDock?.id === 'ai').toBe(false);
      expect(store.get(assistantKeptAtom) && store.get(rightDockAtom) === 'ai').toBe(false);
    }
  });

  it('marks the AI button while a reply is on its way or arrived out of sight, and not while it is shown', () => {
    openRightDock('ai');
    store.set(assistantReplyAtom, { running: true, unseen: false });
    expect(store.get(assistantMarkAtom)).toBeNull();

    openRightDock('runs');
    expect(store.get(assistantMarkAtom)).toBe('replying');
    store.set(assistantReplyAtom, { running: false, unseen: true });
    expect(store.get(assistantMarkAtom)).toBe('replied');
    closeRightDock('runs');
    expect(store.get(assistantMarkAtom)).toBe('replied');

    openRightDock('ai');
    expect(store.get(assistantMarkAtom)).toBeNull();

    // Out of sight for want of room counts the same.
    resetLayoutWidth(800);
    store.set(aiDrawerWidthAtom, 520);
    store.set(assistantReplyAtom, { running: true, unseen: false });
    openPanel('data');
    expect(store.get(shellLayoutAtom).rightDock).toEqual({ id: 'ai', collapsed: true });
    expect(store.get(assistantMarkAtom)).toBe('replying');
  });
});

describe('panels: one per side', () => {
  beforeEach(() => resetLayout());
  afterEach(() => resetLayout());

  it('opens a panel in place of the one docked on its side, and closes an open dialog panel', () => {
    openPanel('data');
    openPanel('nodes');
    expect(store.get(openPanelsAtom)).toEqual(['nodes']);

    openPanel('settings');
    expect(store.get(openPanelsAtom)).toEqual(['nodes', 'settings']);
    openPanel('environments');
    expect(store.get(openPanelsAtom)).toEqual(['environments']);

    // The other side is another panel's.
    setPanelSide('data', 'right');
    openPanel('data');
    expect(store.get(openPanelsAtom)).toEqual(['environments', 'data']);
    openPanel('nodes');
    expect(store.get(openPanelsAtom)).toEqual(['data', 'nodes']);

    closePanel('nodes');
    expect(store.get(openPanelsAtom)).toEqual(['data']);
  });

  it('toggles a panel from its rail button whichever panel was opened last', () => {
    setPanelSide('data', 'right');
    togglePanel('nodes');
    togglePanel('data');
    expect(store.get(openPanelsAtom)).toEqual(['nodes', 'data']);
    // One click closes the panel opened first: its button is lit while it is open.
    togglePanel('nodes');
    expect(store.get(openPanelsAtom)).toEqual(['data']);
    togglePanel('data');
    expect(store.get(openPanelsAtom)).toEqual([]);
  });

  it('leaves the panels and the right side as they are when the console opens and closes', () => {
    openPanel('nodes');
    openRightDock('runs');
    toggleConsole();
    expect(store.get(consoleOpenAtom)).toBe(true);
    expect(store.get(shellLayoutAtom)).toMatchObject({
      consoleOpen: true, rightDock: { id: 'runs', collapsed: false }, panels: [{ id: 'nodes', collapsed: false }],
    });
    toggleConsole();
    expect(store.get(consoleOpenAtom)).toBe(false);
    expect(store.get(openPanelsAtom)).toEqual(['nodes']);
    expect(store.get(rightDockAtom)).toBe('runs');
  });

  it('opens the Nodes panel and asks it for the search caret every time', () => {
    const before = store.get(nodeSearchFocusAtom);
    openNodeSearch();
    openNodeSearch();
    expect(store.get(openPanelsAtom)).toEqual(['nodes']);
    expect(store.get(nodeSearchFocusAtom)).toBe(before + 2);
  });

  it('floats panels beside the docked ones, docks them again in place of what is there, and keeps widths in bounds, all stored', () => {
    openPanel('data');
    toggleFloatingPanel('data');
    // A floating panel holds no side: Nodes docks without closing it.
    openPanel('nodes');
    openPanel('templates');
    expect(store.get(shellLayoutAtom).dialogs).toEqual(['templates']);
    expect(store.get(shellLayoutAtom).panels.map(placed => [placed.id, placed.placement])).toEqual([['data', 'float'], ['nodes', 'left']]);
    expect(store.get(floatingPanelsAtom)).toEqual({ data: { x: 80, y: 72 } });
    expect(JSON.parse(localStorage.getItem('bionodulo.panel.floats')!)).toEqual({ data: { x: 80, y: 72 } });

    setPanelWidth('data', 9000);
    setPanelWidth('nodes', 12);
    expect(store.get(panelWidthsAtom)).toEqual({ data: 620, nodes: 280 });
    expect(JSON.parse(localStorage.getItem('bionodulo.panel.widths')!)).toEqual({ data: 620, nodes: 280 });

    setFloatingPanel('data', { x: -50, y: 99999 });
    expect(store.get(floatingPanelsAtom).data).toEqual({ x: 12, y: window.innerHeight - 180 });
    // Docked again on the left, it takes the side from Nodes.
    toggleFloatingPanel('data');
    expect(store.get(floatingPanelsAtom)).toEqual({});
    expect(store.get(openPanelsAtom)).toEqual(['data', 'templates']);

    togglePanelSide('data');
    expect(store.get(shellLayoutAtom).panels).toEqual([{ id: 'data', placement: 'right', width: 620, max: 620, collapsed: false }]);
    expect(JSON.parse(localStorage.getItem('bionodulo.panel.rightDocked')!)).toEqual({ data: true });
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

describe('what the docks take from the canvas', () => {
  beforeEach(() => resetLayout());
  afterEach(() => {
    resetLayout();
    setSetting('bionodulo.showMinimap', true);
  });

  function Shell({ canvasEmpty = false }: { canvasEmpty?: boolean }) {
    const { className, style, canvasRef } = useShellLayout({ canvasEmpty });
    return <div data-testid="shell" className={className} style={style}><div ref={canvasRef} data-testid="canvas" /></div>;
  }
  // jsdom lays nothing out: the canvas is as large as the test says.
  function renderShell(windowWidth: number, canvas: { width: number; height: number }, props: { canvasEmpty?: boolean } = {}) {
    vi.stubGlobal('innerWidth', windowWidth);
    vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (this: HTMLElement) {
      const size = this.dataset.testid === 'canvas' ? canvas : { width: 0, height: 0 };
      return { x: 0, y: 0, top: 0, left: 0, right: size.width, bottom: size.height, ...size, toJSON: () => ({}) } as DOMRect;
    });
    onTestFinished(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); });
    render(<Shell {...props} />);
    const shell = screen.getByTestId('shell');
    return {
      shell,
      inset: (side: 'left' | 'right') => shell.style.getPropertyValue(`--${side}-panel-inset`),
      island: () => [shell.style.getPropertyValue('--canvas-chrome-center'), shell.style.getPropertyValue('--canvas-chrome-width')],
    };
  }

  it('covers nothing of the canvas in a wide window: the docks have their own columns', () => {
    const view = renderShell(1440, { width: 1376, height: 824 });
    act(() => { openPanel('nodes'); openRightDock('runs'); });
    expect(view.shell).toHaveClass('app-shell', 'docks-docked');
    expect(view.shell).not.toHaveClass('docks-overlay');
    expect(store.get(shellLayoutAtom)).toMatchObject({ mode: 'docked', insets: { left: 0, right: 0 } });
    expect(view.inset('left')).toBe('0px');
    expect(view.inset('right')).toBe('0px');
    // The measured canvas is what the layout knows.
    expect(store.get(editorBoundsAtom)).toEqual({ windowWidth: 1440, width: 1376, height: 824 });
  });

  it('lies over the canvas in a narrow window and says how much it covers', () => {
    const view = renderShell(1024, { width: 960, height: 624 });
    act(() => { openPanel('nodes'); });
    expect(view.shell).toHaveClass('docks-overlay');
    expect(view.inset('left')).toBe('340px');
    expect(view.inset('right')).toBe('0px');
    // Runs beside Nodes would leave 240 px: Nodes steps out of sight, and 580 px hold the minimap.
    act(() => { openRightDock('runs'); });
    expect(view.inset('left')).toBe('0px');
    expect(view.inset('right')).toBe('380px');
    expect(view.shell).not.toHaveClass('canvas-crowded');
    act(() => { openPanel('nodes'); });
    expect(view.inset('left')).toBe('340px');
    expect(view.inset('right')).toBe('0px');

    // Focus mode hides the docks: nothing is covered.
    act(() => { store.set(focusModeAtom, true); });
    expect(view.shell).toHaveClass('focus-mode');
    expect(view.inset('left')).toBe('0px');
    expect(view.shell).not.toHaveClass('canvas-crowded');
  });

  it('keeps the status island in the middle of a wide canvas and between the zoom buttons and the minimap of a narrow one', () => {
    const wide = renderShell(1440, { width: 1376, height: 824 });
    expect(wide.island()).toEqual(['688px', '1376px']);
    expect(wide.shell).not.toHaveClass('canvas-compact');
  });

  it('moves the island clear of the smaller minimap on a narrow canvas, and gives it the width when there is no minimap', () => {
    const view = renderShell(1440, { width: 656, height: 824 });
    // 656 px between two docks: zoom buttons (48) on the left, the smaller minimap (182) on the right.
    expect(view.shell).toHaveClass('canvas-compact');
    expect(view.shell).not.toHaveClass('canvas-crowded');
    expect(view.island()).toEqual(['261px', '426px']);

    act(() => { setSetting('bionodulo.showMinimap', false); });
    expect(view.island()).toEqual(['352px', '608px']);
  });

  it('counts no minimap on an empty canvas, and hides minimap and zoom buttons on a canvas too low for them', () => {
    const empty = renderShell(1440, { width: 656, height: 180 }, { canvasEmpty: true });
    expect(empty.island()).toEqual(['352px', '608px']);
    expect(empty.shell).toHaveClass('canvas-short');
  });

  it('keeps the minimap and the node count off the nodes of a low canvas (a tall console in a small window)', () => {
    // 1024 x 700 with the console open: 345 px of canvas.
    const low = renderShell(1024, { width: 960, height: 345 });
    expect(low.shell).toHaveClass('canvas-low');
    expect(low.shell).not.toHaveClass('canvas-short');
    // The island has the width the minimap leaves no more.
    expect(low.island()).toEqual(['480px', '960px']);
  });

  it('keeps both on a canvas that is tall enough', () => {
    const tall = renderShell(1440, { width: 1376, height: 545 });
    expect(tall.shell).not.toHaveClass('canvas-low');
  });
});

describe('the panel dock', () => {
  const host = { workflow: { id: 'wf' } } as PanelHostContext;
  beforeEach(async () => {
    resetLayout();
    environmentMounts.count = 0;
    await setLanguage('en');
  });
  afterEach(() => resetLayout());

  it('frames an open panel, and keeps it mounted as it moves between the sides and floats', async () => {
    const { container } = render(<PanelDock host={host} />);
    act(() => openPanel('environments'));
    const draft = await screen.findByRole('textbox', { name: 'environment draft' });
    fireEvent.change(draft, { target: { value: 'pinned packages' } });
    const frame = () => container.querySelector<HTMLElement>('.rail-panel-wrap')!;
    expect(frame()).toHaveClass('docked-left');
    expect(frame()).toHaveStyle({ width: '340px' });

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

  it('keeps a panel mounted, hidden and out of reach while the window has no room for it, and shows it again with what it held', async () => {
    resetLayout(800);
    const { container } = render(<PanelDock host={host} />);
    act(() => openPanel('environments'));
    const draft = await screen.findByRole('textbox', { name: 'environment draft' });
    fireEvent.change(draft, { target: { value: 'unsent' } });
    draft.focus();

    act(() => openRightDock('runs'));
    const frame = container.querySelector<HTMLElement>('.rail-panel-wrap')!;
    expect(frame).toHaveClass('is-collapsed');
    expect(frame).toHaveAttribute('inert');
    expect(frame).toHaveAttribute('aria-hidden', 'true');
    expect(store.get(openPanelsAtom)).toEqual(['environments']);

    act(() => closeRightDock('runs'));
    expect(frame).not.toHaveClass('is-collapsed');
    expect(frame).not.toHaveAttribute('inert');
    expect(screen.getByRole('textbox', { name: 'environment draft' })).toHaveValue('unsent');
    expect(environmentMounts.count).toBe(1);
  });

  it('closes the panel that holds the focus on Escape and gives the focus back to its rail button', async () => {
    const commands = installTestCommands({ services: { togglePanel } });
    onTestFinished(commands.dispose);
    const onWindowKey = vi.fn();
    window.addEventListener('keydown', onWindowKey);
    onTestFinished(() => window.removeEventListener('keydown', onWindowKey));
    render(<><LeftRail /><PanelDock host={host} /></>);

    // A panel of the More menu has a rail button while it is open; closed, More stands in for it.
    act(() => openPanel('environments'));
    const draft = await screen.findByRole('textbox', { name: 'environment draft' });
    draft.focus();
    fireEvent.keyDown(draft, { key: 'Escape' });
    expect(store.get(openPanelsAtom)).toEqual([]);
    expect(screen.getByRole('button', { name: 'More panels' })).toHaveFocus();
    // The key was the panel's: it does not also leave a subgraph or close a node's log.
    expect(onWindowKey).not.toHaveBeenCalled();

    // Kept in the rail, the panel's own button gets the focus.
    act(() => { store.set(railPinnedAtom, ['runtimeArtifacts']); });
    onTestFinished(() => { store.set(railPinnedAtom, []); });
    act(() => openPanel('runtimeArtifacts'));
    const refresh = await screen.findByRole('button', { name: 'Refresh artifacts' });
    refresh.focus();
    fireEvent.keyDown(refresh, { key: 'Escape' });
    expect(store.get(openPanelsAtom)).toEqual([]);
    expect(screen.getByRole('button', { name: 'Runtime artifacts' })).toHaveFocus();
  });

  it('leaves Escape to a field that used it, and to the canvas when the focus is not in a panel', async () => {
    render(<><button type="button">On the canvas</button><PanelDock host={host} /></>);
    act(() => openPanel('environments'));
    const filter = await screen.findByRole('textbox', { name: 'environment filter' });
    filter.focus();
    fireEvent.keyDown(filter, { key: 'Escape' });
    expect(store.get(openPanelsAtom)).toEqual(['environments']);
    expect(filter).toHaveFocus();

    const outside = screen.getByRole('button', { name: 'On the canvas' });
    outside.focus();
    fireEvent.keyDown(outside, { key: 'Escape' });
    expect(store.get(openPanelsAtom)).toEqual(['environments']);
  });

  it('keeps the Environment panel open when Escape cancels a rename in it', async () => {
    realEnvironmentPanel.on = true;
    vi.mocked(apiGet).mockImplementation(async (path: string) => {
      if (path !== '/manager/environments') throw new Error('offline');
      return { environments: [{ id: 'env-1', name: 'analysis', path: '/envs/env-1', packages: [], package_count: 0, ready: true, status: 'ready' }] };
    });
    onTestFinished(() => {
      realEnvironmentPanel.on = false;
      vi.mocked(apiGet).mockReset().mockRejectedValue(new Error('offline'));
    });
    const { container } = render(<PanelDock host={host} />);
    act(() => openPanel('environments'));

    fireEvent.click(await screen.findByRole('button', { name: 'Options' }));
    fireEvent.click(await screen.findByRole('menuitem', { name: 'Rename' }));
    const field = await screen.findByDisplayValue('analysis');
    expect(field).toHaveFocus();
    fireEvent.change(field, { target: { value: 'analysis-2' } });

    // The key was the field's: the rename is dropped and the panel stays.
    fireEvent.keyDown(field, { key: 'Escape' });
    expect(screen.queryByDisplayValue('analysis-2')).not.toBeInTheDocument();
    expect(screen.getByText('analysis')).toBeInTheDocument();
    expect(vi.mocked(apiPost).mock.calls.filter(([path]) => path.includes('/rename'))).toEqual([]);
    expect(store.get(openPanelsAtom)).toEqual(['environments']);
    expect(container.querySelector('.rail-panel-wrap')).not.toBeNull();

    // The focus is back on the control the rename was started from, inside the
    // panel, so the next Escape closes the panel as it does everywhere else.
    const options = screen.getByRole('button', { name: 'Options' });
    expect(options).toHaveFocus();
    fireEvent.keyDown(options, { key: 'Escape' });
    expect(store.get(openPanelsAtom)).toEqual([]);
  });

  it('returns the focus to the control a rename was started from when Enter confirms it', async () => {
    realEnvironmentPanel.on = true;
    vi.mocked(apiGet).mockImplementation(async (path: string) => {
      if (path !== '/manager/environments') throw new Error('offline');
      return { environments: [{ id: 'env-1', name: 'analysis', path: '/envs/env-1', packages: [], package_count: 0, ready: true, status: 'ready' }] };
    });
    vi.mocked(apiPost).mockResolvedValue({});
    onTestFinished(() => {
      realEnvironmentPanel.on = false;
      vi.mocked(apiGet).mockReset().mockRejectedValue(new Error('offline'));
      vi.mocked(apiPost).mockReset();
    });
    render(<PanelDock host={host} />);
    act(() => openPanel('environments'));

    fireEvent.click(await screen.findByRole('button', { name: 'Options' }));
    fireEvent.click(await screen.findByRole('menuitem', { name: 'Rename' }));
    const field = await screen.findByDisplayValue('analysis');
    fireEvent.change(field, { target: { value: 'analysis-2' } });
    await act(async () => { fireEvent.keyDown(field, { key: 'Enter' }); });

    expect(vi.mocked(apiPost).mock.calls.filter(([path]) => path.includes('/rename'))).toEqual([
      ['/manager/environments/env-1/rename', { name: 'analysis-2' }],
    ]);
    await waitFor(() => expect(screen.queryByDisplayValue('analysis-2')).not.toBeInTheDocument());
    // The focus is not left on nothing: the next Escape still reaches the panel.
    const options = screen.getByRole('button', { name: 'Options' });
    expect(options).toHaveFocus();
    fireEvent.keyDown(options, { key: 'Escape' });
    expect(store.get(openPanelsAtom)).toEqual([]);
  });

  it('shows a dialog panel without a dock frame and closes it from the dialog', async () => {
    const { container } = render(<PanelDock host={host} />);
    act(() => openPanel('templates'));
    expect(await screen.findByRole('dialog', { name: 'Templates' })).toBeInTheDocument();
    expect(container.querySelector('.rail-panel-wrap')).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: 'Close templates' }));
    expect(store.get(openPanelsAtom)).toEqual([]);
  });

  it('lets the user leave a dialog panel whose code does not arrive', async () => {
    render(<PanelDock host={host} />);
    act(() => openPanel('settings'));
    const waiting = await screen.findByRole('dialog', { name: 'Loading Settings...' });
    expect(waiting).toHaveAttribute('aria-modal', 'true');
    expect(document.querySelector('.modal-overlay:not(:has([role="dialog"]))')).toBeNull();

    fireEvent.keyDown(document.activeElement ?? document.body, { key: 'Escape' });
    expect(store.get(openPanelsAtom)).toEqual([]);
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();

    act(() => openPanel('settings'));
    fireEvent.click(await screen.findByRole('button', { name: 'Close' }));
    expect(store.get(openPanelsAtom)).toEqual([]);
  });
});

describe('the right dock', () => {
  const workflow: Workflow = { id: 'wf', version: '1', app: 'bionodulo', name: 'Flow', description: '', nodes: [], edges: [], groups: [] };
  const props = (): Omit<RightDockProps, 'dock' | 'assistantKept'> => ({
    runs: {} as RightDockProps['runs'],
    comments: { comments: [], currentUser: { id: 'u', name: 'U', color: '#000' }, focusNode: vi.fn() } as unknown as RightDockProps['comments'],
    workflow,
    applyWorkflow: vi.fn(),
    aiDrawerRef: vi.fn(),
  });
  function Dock() {
    const layout = useAtomValue(shellLayoutAtom);
    return <RightDock dock={layout.rightDock} assistantKept={layout.assistantKept} {...props()} />;
  }

  beforeEach(async () => {
    resetLayout();
    await setLanguage('en');
  });
  afterEach(() => resetLayout());

  it('shows Runs, the assistant or the comments: whichever holds the right side', async () => {
    const { container } = render(<Dock />);
    expect(container.querySelector('.right-dock')).toBeNull();

    act(() => openRightDock('runs'));
    // The Runs panel's code loads the first time it opens.
    expect(await screen.findByRole('complementary', { name: 'Runs' })).toBeInTheDocument();
    expect(container.querySelector('.right-dock')).toHaveAttribute('data-dock', 'runs');

    act(() => openRightDock('ai'));
    expect(await screen.findByLabelText('AI stand-in')).toBeInTheDocument();
    expect(screen.queryByRole('complementary', { name: 'Runs' })).not.toBeInTheDocument();

    act(() => openRightDock('comments'));
    expect(await screen.findByLabelText('Comments')).toBeInTheDocument();
    // The assistant it replaced is kept out of sight, not shown beside it.
    expect(screen.getByLabelText('AI stand-in')).toHaveAttribute('data-hidden', 'true');
    expect(container.querySelectorAll('.right-dock')).toHaveLength(1);
    expect(container.querySelector('.right-dock')).toHaveAttribute('data-dock', 'comments');

    fireEvent.click(screen.getByRole('button', { name: 'Close comments' }));
    expect(store.get(rightDockAtom)).toBeNull();
    expect(container.querySelector('.right-dock')).toBeNull();
  });

  it('keeps a replaced assistant in an element of its own, hidden and inert, and shows the same one again', async () => {
    const { container } = render(<Dock />);
    act(() => openRightDock('ai'));
    const draft = await screen.findByRole('textbox', { name: 'AI draft' });
    fireEvent.change(draft, { target: { value: 'half a question' } });
    const drawer = screen.getByLabelText('AI stand-in');
    const shownIn = drawer.parentElement!;
    expect(shownIn).toHaveClass('right-dock');
    expect(shownIn).not.toHaveAttribute('inert');

    act(() => openRightDock('runs'));
    const kept = container.querySelector('.right-dock-kept')!;
    expect(kept).toBe(shownIn);
    expect(kept).not.toHaveClass('right-dock');
    expect(kept).toHaveAttribute('inert');
    expect(kept).toHaveAttribute('aria-hidden', 'true');
    expect(kept).not.toHaveAttribute('data-dock');
    expect(screen.getByLabelText('AI stand-in')).toBe(drawer);
    expect(drawer).toHaveAttribute('data-hidden', 'true');
    // One thing is shown: the Runs panel.
    expect([...container.querySelectorAll('.right-dock:not(.is-collapsed)')].map(dock => dock.getAttribute('data-dock'))).toEqual(['runs']);

    // Escape from the Runs panel closes Runs, not the assistant.
    fireEvent.keyDown(await screen.findByRole('textbox', { name: 'Filter runs' }), { key: 'Escape' });
    expect(store.get(rightDockAtom)).toBeNull();
    expect(screen.getByLabelText('AI stand-in')).toBe(drawer);

    act(() => toggleAIDrawer());
    expect(screen.getByLabelText('AI stand-in')).toBe(drawer);
    expect(drawer).toHaveAttribute('data-hidden', 'false');
    expect(drawer.parentElement).toHaveClass('right-dock');
    expect(drawer.parentElement).toHaveAttribute('data-dock', 'ai');
    expect(drawer.parentElement).not.toHaveAttribute('inert');
    expect(screen.getByRole('textbox', { name: 'AI draft' })).toHaveValue('half a question');

    // Closed on purpose, it goes.
    act(() => toggleAIDrawer());
    expect(screen.queryByLabelText('AI stand-in')).not.toBeInTheDocument();
    expect(container.querySelector('.right-dock-kept')).toBeNull();
  });

  it('keeps the assistant mounted with its draft while the window has no room for it', async () => {
    resetLayout(800);
    const { container } = render(<Dock />);
    act(() => { openRightDock('ai'); store.set(aiDrawerWidthAtom, 520); });
    const draft = await screen.findByRole('textbox', { name: 'AI draft' });
    fireEvent.change(draft, { target: { value: 'half a question' } });

    act(() => openPanel('data'));
    const dock = container.querySelector('.right-dock')!;
    expect(dock).toHaveClass('is-collapsed');
    expect(dock).toHaveAttribute('inert');
    expect(dock.querySelector('.ai-drawer')).toHaveAttribute('data-hidden', 'true');

    act(() => closePanel('data'));
    expect(dock).not.toHaveClass('is-collapsed');
    expect(screen.getByRole('textbox', { name: 'AI draft' })).toHaveValue('half a question');
  });

  it('closes on Escape from inside it and gives the focus back to the button that opened it', async () => {
    render(<><header className="topbar"><button type="button" className="runs-button">Runs</button></header><Dock /></>);
    act(() => openRightDock('runs'));
    const filter = await screen.findByRole('textbox', { name: 'Filter runs' });
    filter.focus();

    fireEvent.keyDown(filter, { key: 'Escape' });
    expect(store.get(rightDockAtom)).toBeNull();
    expect(screen.getByRole('button', { name: 'Runs' })).toHaveFocus();
  });
});

describe('the assistant\'s width', () => {
  // jsdom lays nothing out: an element is as wide as its inline style says,
  // and the size observers fire when the test says so.
  const observers = new Set<() => void>();
  class FakeResizeObserver {
    private readonly callback: () => void;
    constructor(callback: () => void) { this.callback = callback; }
    observe() { observers.add(this.callback); }
    unobserve() {}
    disconnect() { observers.delete(this.callback); }
  }
  function Editor() {
    const { layout, aiDrawerRef } = useShellLayout({ canvasEmpty: false });
    return (
      <RightDock
        dock={layout.rightDock}
        assistantKept={layout.assistantKept}
        runs={{} as RightDockProps['runs']}
        comments={{} as RightDockProps['comments']}
        workflow={{ id: 'wf', version: '1', app: 'bionodulo', name: 'Flow', description: '', nodes: [], edges: [], groups: [] }}
        applyWorkflow={vi.fn()}
        aiDrawerRef={aiDrawerRef}
      />
    );
  }

  beforeEach(() => {
    resetLayout(1024);
    aiDrawer.width = 420;
    vi.stubGlobal('ResizeObserver', FakeResizeObserver);
    vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (this: HTMLElement) {
      const width = parseFloat(this.style.width) || 0;
      return { x: 0, y: 0, top: 0, left: 0, right: width, bottom: 0, width, height: 0, toJSON: () => ({}) } as DOMRect;
    });
  });
  afterEach(() => {
    resetLayout();
    observers.clear();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it('is measured when the drawer mounts, follows its resizes, and is given back when it closes', async () => {
    render(<Editor />);
    // Nothing is covered before the drawer is on screen (its code arrives on first use).
    expect(store.get(shellLayoutAtom).insets.right).toBe(0);
    act(() => openRightDock('ai'));

    await waitFor(() => expect(store.get(aiDrawerWidthAtom)).toBe(420));
    expect(store.get(shellLayoutAtom).insets.right).toBe(420);

    // The user drags the drawer's edge: the observer started on the mounted drawer reports it.
    (document.querySelector('.ai-drawer') as HTMLElement).style.width = '460px';
    act(() => { for (const measure of observers) measure(); });
    expect(store.get(aiDrawerWidthAtom)).toBe(460);

    act(() => closeRightDock('ai'));
    expect(store.get(aiDrawerWidthAtom)).toBe(0);
    expect(store.get(shellLayoutAtom).insets.right).toBe(0);
  });

  it('covers nothing while the assistant is kept behind another occupant or behind nothing', async () => {
    render(<Editor />);
    act(() => openRightDock('ai'));
    await waitFor(() => expect(store.get(aiDrawerWidthAtom)).toBe(420));

    act(() => openRightDock('comments'));
    expect(store.get(shellLayoutAtom).insets.right).toBe(320);
    act(() => closeRightDock('comments'));
    expect(document.querySelector('.ai-drawer')).not.toBeNull();
    expect(store.get(shellLayoutAtom).insets.right).toBe(0);
  });
});

describe('the console', () => {
  beforeEach(() => resetLayout());
  afterEach(() => resetLayout());

  it('opens beside what is open: it has its own row and closes nothing', () => {
    resetLayout(800);
    openPanel('data');
    showConsole();
    expect(store.get(shellLayoutAtom)).toMatchObject({ consoleOpen: true, panels: [{ id: 'data', collapsed: false }] });
    togglePanel('data');
    expect(store.get(consoleOpenAtom)).toBe(true);
    expect(store.get(openPanelsAtom)).toEqual([]);
  });
});
