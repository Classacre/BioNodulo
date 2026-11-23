// Layout state of the editor shell. Each atom has one writer:
// features/layout/layoutActions.ts changes what is open, the shell's layout
// hook publishes what it measured, and the console and the canvas register
// their own elements. Everything else reads.

import { atom } from 'jotai';
import { atomWithStorage } from 'jotai/utils';
import type { PanelId } from '../features/panels/panelRegistry';

/** The panel whose rail button is lit; null when none is. The console is not a panel. */
export const railTabAtom = atom<PanelId | null>(null);
/** Open panels, least recently opened first. */
export const openPanelsAtom = atom<readonly PanelId[]>([]);
/** The bottom console (logs, previews, report). */
export const consoleOpenAtom = atom(false);
/** The runs drawer (queue and history). */
export const runsDrawerOpenAtom = atom(false);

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
  width: number;
  height: number;
  /** Distance of the editor area from the top of the window. */
  top: number;
}

/** The editor area under the top bar and the tabs, as the shell last measured it. */
export const editorBoundsAtom = atom<EditorBounds>({
  width: Math.max(0, window.innerWidth - 64),
  height: window.innerHeight - 76,
  top: 76,
});
/** Width the AI drawer takes beside the canvas; 0 while it is closed or not on screen yet. */
export const aiDrawerWidthAtom = atom(0);

/** The console's element while it is mounted: where focus goes when the console hides a panel. */
export const consoleElementAtom = atom<HTMLElement | null>(null);
/**
 * The canvas controls on screen (zoom buttons, minimap), registered by the
 * canvas whenever they appear or go. The console keeps them in view above it.
 */
export const canvasChromeAtom = atom<readonly HTMLElement[]>([]);
