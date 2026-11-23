// Layout state of the editor shell. Each atom has one writer:
// features/layout/layoutActions.ts changes what is open and the shell's layout
// hook publishes what it measured. Everything else reads. What the right side
// of the canvas holds is rightDockAtom in features/layout/dockLayout.ts.

import { atom } from 'jotai';
import { atomWithStorage } from 'jotai/utils';
import type { DockSideName } from '../features/layout/dockLayout';
import type { PanelId } from '../features/panels/panelRegistry';

/** Open panels, least recently opened first; each lights its rail button. The console is not a panel. */
export const openPanelsAtom = atom<readonly PanelId[]>([]);
/** The bottom console (logs, previews, report). */
export const consoleOpenAtom = atom(false);
/** The side of the canvas something was opened on last: it stays when both sides do not fit. */
export const lastDockSideAtom = atom<DockSideName>('left');

const FOCUS_MODE_KEY = 'bionodulo.focus_mode';
const LEGACY_FOCUS_MODE_KEY = 'bionodulo.focusMode';

/** Builds before 2026-05-29 stored focus mode as "1"/"0" under
 * bionodulo.focusMode. Copy that preference to the current key once (unless
 * the current key already holds one), then drop the legacy key. */
export function migrateLegacyFocusMode(): void {
  try {
    const legacy = localStorage.getItem(LEGACY_FOCUS_MODE_KEY);
    if (legacy === null) return;
    if (localStorage.getItem(FOCUS_MODE_KEY) === null) {
      localStorage.setItem(FOCUS_MODE_KEY, JSON.stringify(legacy === '1' || legacy === 'true'));
    }
    localStorage.removeItem(LEGACY_FOCUS_MODE_KEY);
  } catch {
    /* storage unavailable: focus mode simply starts off */
  }
}

migrateLegacyFocusMode();

/** All chrome hidden; the canvas fills the window. */
export const focusModeAtom = atomWithStorage<boolean>(FOCUS_MODE_KEY, false);

export interface FloatingPosition {
  x: number;
  y: number;
}

const PANEL_WIDTHS_KEY = 'bionodulo.panel.widths';
const PANEL_FLOATS_KEY = 'bionodulo.panel.floats';
const PANEL_RIGHT_DOCKED_KEY = 'bionodulo.panel.rightDocked';

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value);
}

interface RecordStorage<T> {
  getItem(key: string, initialValue: Record<string, T>): Record<string, T>;
  setItem(key: string, value: Record<string, T>): void;
  removeItem(key: string): void;
}

/**
 * A localStorage slot, read when the editor loads and written on every change.
 * Entries that do not parse are dropped. No cross-tab sync: two editor windows
 * keep their own panel layout.
 */
function storedRecord<T>(parseEntry: (value: unknown) => T | undefined): RecordStorage<T> {
  return {
    getItem(key, initialValue) {
      try {
        const raw = localStorage.getItem(key);
        const parsed: unknown = raw ? JSON.parse(raw) : null;
        if (!isRecord(parsed)) return initialValue;
        const result: Record<string, T> = {};
        for (const [entry, value] of Object.entries(parsed)) {
          const item = parseEntry(value);
          if (item !== undefined) result[entry] = item;
        }
        return result;
      } catch {
        return initialValue;
      }
    },
    setItem(key, value) {
      try {
        localStorage.setItem(key, JSON.stringify(value));
      } catch {
        /* quota or storage unavailable: the layout lasts for this session */
      }
    },
    removeItem(key) {
      try {
        localStorage.removeItem(key);
      } catch {
        /* storage unavailable */
      }
    },
  };
}

const finiteNumber = (value: unknown) => (typeof value === 'number' && Number.isFinite(value) ? value : undefined);
const position = (value: unknown): FloatingPosition | undefined => {
  if (!isRecord(value)) return undefined;
  const x = finiteNumber(value.x);
  const y = finiteNumber(value.y);
  return x === undefined || y === undefined ? undefined : { x, y };
};
const rightDocked = (value: unknown) => (value ? (true as const) : undefined);

/** The width each panel was last given, by panel id. */
export const panelWidthsAtom = atomWithStorage<Record<string, number>>(
  PANEL_WIDTHS_KEY, {}, storedRecord(finiteNumber), { getOnInit: true },
);
/** Where each floating panel sits; a panel without an entry is docked. */
export const floatingPanelsAtom = atomWithStorage<Record<string, FloatingPosition>>(
  PANEL_FLOATS_KEY, {}, storedRecord(position), { getOnInit: true },
);
/** Panels docked to the right edge; the others dock to the left. */
export const rightDockedPanelsAtom = atomWithStorage<Record<string, true>>(
  PANEL_RIGHT_DOCKED_KEY, {}, storedRecord(rightDocked), { getOnInit: true },
);

const RAIL_PINNED_KEY = 'bionodulo.rail.pinned';

const pinnedPanels = {
  getItem(key: string, initialValue: readonly string[]): readonly string[] {
    try {
      const parsed: unknown = JSON.parse(localStorage.getItem(key) ?? 'null');
      return Array.isArray(parsed) ? parsed.filter((id): id is string => typeof id === 'string') : initialValue;
    } catch {
      return initialValue;
    }
  },
  setItem(key: string, value: readonly string[]): void {
    try {
      localStorage.setItem(key, JSON.stringify(value));
    } catch {
      /* quota or storage unavailable: the choice lasts for this session */
    }
  },
  removeItem(key: string): void {
    try {
      localStorage.removeItem(key);
    } catch {
      /* storage unavailable */
    }
  },
};

/** Panels of the rail's More menu that the user keeps as a rail button, by panel id. */
export const railPinnedAtom = atomWithStorage<readonly string[]>(RAIL_PINNED_KEY, [], pinnedPanels, { getOnInit: true });

export interface EditorBounds {
  /** The window's width: what decides whether panels dock beside the canvas or lie over it. */
  windowWidth: number;
  /** The canvas: what is left of the window beside the rail and the docks, above the console. */
  width: number;
  height: number;
}

/** The window and the canvas area, as the shell last measured them. */
export const editorBoundsAtom = atom<EditorBounds>({
  windowWidth: window.innerWidth,
  width: Math.max(0, window.innerWidth - 64),
  height: Math.max(0, window.innerHeight - 76),
});
/** Width the AI drawer takes beside the canvas; 0 while it is closed or not on screen yet. */
export const aiDrawerWidthAtom = atom(0);
