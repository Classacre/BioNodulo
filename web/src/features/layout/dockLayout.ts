// The two docks beside the canvas. The left one holds a rail panel; the right
// one holds the Runs panel, the AI assistant, the comments, the inspector or a
// rail panel the user moved there: one thing per side. In a wide window a dock
// takes a column and the canvas is narrower; in a narrow one it lies over the
// canvas. When both do not fit, the side opened last stays and the other steps
// out of sight, still mounted, until there is room again. An assistant that
// another occupant replaced is kept the same way (assistantKeptAtom).

import { atom } from 'jotai';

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
/** What the docks leave of the canvas when they can. */
export const MIN_CANVAS_WIDTH = 240;
export const PANEL_MIN_WIDTH = 280;
export const PANEL_MAX_WIDTH = 620;
/** The width of the Runs panel and of the comments. */
export const RUNS_DOCK_WIDTH = 380;
export const COMMENTS_DOCK_WIDTH = 320;

export type DockSideName = 'left' | 'right';

export interface DockRequest {
  /** The width it asks for. */
  width: number;
  /** A rail panel can be given less than it asks for, down to PANEL_MIN_WIDTH; a drawer sizes itself. */
  resizable: boolean;
}

export interface DockSide {
  width: number;
  /** Out of sight for want of room; whatever it holds stays mounted. */
  collapsed: boolean;
}

export interface DockLayout {
  /** 'docked': a dock is a column beside the canvas. 'overlay': it lies over the canvas. */
  mode: 'docked' | 'overlay';
  left: DockSide | null;
  right: DockSide | null;
}

function fitted(request: DockRequest, room: number, available: number): number {
  if (!request.resizable) return request.width;
  const wanted = Math.max(PANEL_MIN_WIDTH, Math.min(PANEL_MAX_WIDTH, request.width));
  return Math.max(0, Math.min(available, Math.max(PANEL_MIN_WIDTH, Math.min(wanted, room))));
}

function least(request: DockRequest): number {
  return request.resizable ? PANEL_MIN_WIDTH : request.width;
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
  const alone = (request: DockRequest | null): DockSide | null =>
    request && { width: fitted(request, room, mainWidth), collapsed: false };
  if (!left || !right) return { mode, left: alone(left), right: alone(right) };

  // The side opened last gets the width it asks for, as far as the other
  // side's least width allows; the other takes what is left.
  const [first, second] = lastOpened === 'left' ? [left, right] : [right, left];
  const firstWidth = fitted(first, room - least(second), mainWidth);
  const fits = firstWidth + least(second) <= room;
  const firstSide: DockSide = fits
    ? { width: firstWidth, collapsed: false }
    : { width: fitted(first, room, mainWidth), collapsed: false };
  const secondSide: DockSide = fits
    ? { width: fitted(second, room - firstWidth, mainWidth), collapsed: false }
    : { width: fitted(second, room, mainWidth), collapsed: true };
  return lastOpened === 'left'
    ? { mode, left: firstSide, right: secondSide }
    : { mode, left: secondSide, right: firstSide };
}
