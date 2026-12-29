// The two docks beside the canvas. The left one holds a rail panel; the right
// one holds the Runs panel, the AI assistant, the comments, the inspector or a
// rail panel the user moved there: one thing per side. In a wide window a dock
// takes a column and the canvas is narrower; in a narrow one it lies over the
// canvas. Together they leave the canvas MIN_CANVAS_WIDTH: when both do not
// fit beside it, the side opened last stays and the other steps out of sight,
// still mounted, until there is room again. An assistant that another
// occupant replaced is kept the same way (assistantKeptAtom).

import { atom } from 'jotai';
import { atomWithStorage } from 'jotai/utils';

/** What the right side holds besides a rail panel docked there. */
export type RightDock = 'runs' | 'ai' | 'comments' | 'inspector';

/** The single owner of the right side. Written only through features/layout/layoutActions. */
export const rightDockAtom = atom<RightDock | null>(null);

/** The Runs panel (queue and history) is what the right side shows. */
export const runsDrawerOpenAtom = atom(get => get(rightDockAtom) === 'runs');

/** The AI assistant is what the right side shows. */
export const aiDrawerOpenAtom = atom(get => get(rightDockAtom) === 'ai');

/**
 * The assistant was open when something else took the right side: it stays
 * mounted, out of sight and inert, so a reply on its way finishes and an
 * unsent message and its files are there when it is shown again. It stays so
 * after that other occupant closes, until the AI button shows it or it is
 * closed on purpose. Never true while the right side shows the assistant.
 * Written only through features/layout/layoutActions.
 */
export const assistantKeptAtom = atom(false);

/** What the assistant's reply is doing, published by the assistant while it is mounted. */
export interface AssistantReply {
  /** A reply is on its way. */
  running: boolean;
  /** A reply arrived while the assistant was out of sight, and it has not been shown since. */
  unseen: boolean;
}

export const IDLE_ASSISTANT_REPLY: AssistantReply = { running: false, unseen: false };

export const assistantReplyAtom = atom<AssistantReply>(IDLE_ASSISTANT_REPLY);

/** From this window width on, an open panel takes a column instead of covering the canvas. */
export const DOCK_MIN_WINDOW_WIDTH = 1100;
/**
 * What the docks leave of the canvas, whichever of them are open: room for two
 * nodes side by side with the link between them (2 x 220 px and 40 px) at
 * 100 % zoom, which also holds the empty canvas's start card with its margins.
 * Only a single dock that cannot be narrower (Runs, the comments) or a window
 * too small for its least width leaves less.
 */
export const MIN_CANVAS_WIDTH = 480;
export const PANEL_MIN_WIDTH = 280;
export const PANEL_MAX_WIDTH = 620;
/** The width of the Runs panel and of the comments. */
export const RUNS_DOCK_WIDTH = 380;
export const COMMENTS_DOCK_WIDTH = 320;
/** The inspector's width until it is resized, and how far it can be resized. */
export const INSPECTOR_WIDTH = 360;
export const INSPECTOR_MIN_WIDTH = 300;
export const INSPECTOR_MAX_WIDTH = 560;

function storedInspectorWidth() {
  return {
    getItem(key: string, initialValue: number): number {
      try {
        const value: unknown = JSON.parse(localStorage.getItem(key) ?? 'null');
        return typeof value === 'number' && Number.isFinite(value)
          ? Math.max(INSPECTOR_MIN_WIDTH, Math.min(INSPECTOR_MAX_WIDTH, value))
          : initialValue;
      } catch {
        return initialValue;
      }
    },
    setItem(key: string, value: number): void {
      try {
        localStorage.setItem(key, JSON.stringify(value));
      } catch {
        /* storage unavailable: the width lasts for this session */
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
}

/** The width the inspector was last given. Written only through features/layout/layoutActions. */
export const inspectorWidthAtom = atomWithStorage<number>(
  'bionodulo.inspector.width', INSPECTOR_WIDTH, storedInspectorWidth(), { getOnInit: true },
);

export type DockSideName = 'left' | 'right';

export interface DockRequest {
  /** The width it asks for. */
  width: number;
  /**
   * How narrow and how wide the layout may make it: a rail panel from
   * PANEL_MIN_WIDTH to PANEL_MAX_WIDTH, the inspector from
   * INSPECTOR_MIN_WIDTH to INSPECTOR_MAX_WIDTH, the assistant from its least
   * width on; Runs and the comments have one width (both are that width).
   */
  min: number;
  max: number;
}

export interface DockSide {
  width: number;
  /** The widest it can be made while the other side stays as it is: where resizing it stops. */
  max: number;
  /** Out of sight for want of room; whatever it holds stays mounted. */
  collapsed: boolean;
}

export interface DockLayout {
  /** 'docked': a dock is a column beside the canvas. 'overlay': it lies over the canvas. */
  mode: 'docked' | 'overlay';
  left: DockSide | null;
  right: DockSide | null;
}

/**
 * The widest `request` may be in `room`: never under its least width, as
 * long as the window has that much, and never more than the window has.
 */
function widest(request: DockRequest, room: number, available: number): number {
  return Math.max(0, Math.min(available, Math.max(request.min, Math.min(request.max, room))));
}

/** A dock side in `room`: the width it asks for as far as that room allows. */
function placed(request: DockRequest, room: number, available: number): DockSide {
  const max = widest(request, room, available);
  const wanted = Math.max(request.min, Math.min(request.max, request.width));
  return { width: Math.min(wanted, max), max, collapsed: false };
}

/**
 * Where the docks go in a window `windowWidth` wide, whose docks and canvas
 * share `mainWidth` (the window without the rail).
 */
export function dockLayout(input: {
  windowWidth: number;
  mainWidth: number;
  left: DockRequest | null;
  right: DockRequest | null;
  /** The side opened last. */
  lastOpened: DockSideName;
}): DockLayout {
  const { windowWidth, mainWidth, left, right, lastOpened } = input;
  const mode = windowWidth >= DOCK_MIN_WINDOW_WIDTH ? 'docked' : 'overlay';
  const room = mainWidth - MIN_CANVAS_WIDTH;
  const alone = (request: DockRequest | null): DockSide | null => request && placed(request, room, mainWidth);
  if (!left || !right) return { mode, left: alone(left), right: alone(right) };

  // The side opened last gets the width it asks for, as far as the other
  // side's least width allows; the other takes what is left. When the other
  // side does not fit even at its least, it steps out of sight.
  const [first, second] = lastOpened === 'left' ? [left, right] : [right, left];
  const beside = placed(first, room - second.min, mainWidth);
  const fits = beside.width + second.min <= room;
  const firstSide = fits ? beside : placed(first, room, mainWidth);
  const secondSide: DockSide = fits
    ? placed(second, room - beside.width, mainWidth)
    : { ...placed(second, room, mainWidth), collapsed: true };
  return lastOpened === 'left'
    ? { mode, left: firstSide, right: secondSide }
    : { mode, left: secondSide, right: firstSide };
}
