import { useLayoutEffect, useState, type CSSProperties } from 'react';
import { useAtomValue, useSetAtom } from 'jotai';
import { useResponsiveEditorLayout } from '../../hooks/useResponsiveEditorLayout';
import { useSetting } from '../../settings/store';
import { aiDrawerWidthAtom, editorBoundsAtom, focusModeAtom } from '../../state/layoutAtoms';
import { shellLayoutAtom, type ShellLayout } from './shellLayout';

/** Below this the canvas has no room for the minimap beside the status island. */
const MINIMAP_MIN_WIDTH = 520;
/** Below this the minimap is drawn at three quarters of its size. */
const MINIMAP_FULL_MIN_WIDTH = 1000;
/** Below this the canvas is too low for the zoom buttons and the minimap. */
const CHROME_MIN_HEIGHT = 200;
/** Below this the minimap and the node count would lie on the nodes in view: they step aside. */
const OVERLAYS_MIN_HEIGHT = 440;
/** From this width on the status island sits in the middle of the canvas and still clears the minimap. */
const ISLAND_CENTRED_MIN_WIDTH = 700;
/** What the zoom buttons and the smaller minimap take of the canvas's bottom edge, with their margins. */
const CONTROLS_RESERVE = 48;
const MINIMAP_RESERVE = 182;

export interface ShellLayoutView {
  layout: ShellLayout;
  className: string;
  style: CSSProperties;
  /** Receives the canvas area's element, which the layout measures. */
  canvasRef: (element: HTMLElement | null) => void;
  /** Receives the AI drawer's element while it is on screen, for its width to be measured. */
  aiDrawerRef: (element: HTMLElement | null) => void;
}

/**
 * The shell's layout for this render. Measures the window, the canvas area
 * and the AI drawer, publishes the measurements for the layout to derive
 * from, and turns the result into the shell's class names and CSS variables.
 * `canvasEmpty`: the open workflow has no node, so the canvas shows no minimap.
 */
export function useShellLayout({ canvasEmpty }: { canvasEmpty: boolean }): ShellLayoutView {
  const [canvas, canvasRef] = useState<HTMLElement | null>(null);
  const focusMode = useAtomValue(focusModeAtom);
  const [showMinimap] = useSetting('bionodulo.showMinimap');
  const measured = useResponsiveEditorLayout(canvas);

  const setBounds = useSetAtom(editorBoundsAtom);
  const setAiWidth = useSetAtom(aiDrawerWidthAtom);
  const { bounds, aiWidth } = measured;
  useLayoutEffect(() => {
    setBounds(bounds);
  }, [bounds, setBounds]);
  useLayoutEffect(() => {
    setAiWidth(aiWidth);
  }, [aiWidth, setAiWidth]);

  const layout = useAtomValue(shellLayoutAtom);
  const { insets } = layout;
  const free = Math.max(0, layout.bounds.width - insets.left - insets.right);
  const crowded = free < MINIMAP_MIN_WIDTH;
  const short = layout.bounds.height < CHROME_MIN_HEIGHT;
  const low = layout.bounds.height < OVERLAYS_MIN_HEIGHT;
  // The status island keeps to the middle of the canvas while that leaves the
  // minimap alone; on a narrower canvas it takes the space between the zoom
  // buttons and the minimap.
  const tight = free < ISLAND_CENTRED_MIN_WIDTH;
  const minimapShown = showMinimap && !canvasEmpty && !crowded && !low;
  const islandLeft = insets.left + (tight ? CONTROLS_RESERVE : 0);
  const islandWidth = Math.max(0, free - (tight ? CONTROLS_RESERVE + (minimapShown ? MINIMAP_RESERVE : 0) : 0));

  const className = [
    'app-shell',
    layout.mode === 'docked' ? 'docks-docked' : 'docks-overlay',
    focusMode ? 'focus-mode' : '',
    crowded ? 'canvas-crowded' : '',
    free < MINIMAP_FULL_MIN_WIDTH ? 'canvas-compact' : '',
    short ? 'canvas-short' : '',
    low ? 'canvas-low' : '',
  ].filter(Boolean).join(' ');
  const style = {
    '--left-panel-inset': `${insets.left}px`,
    '--right-panel-inset': `${insets.right}px`,
    '--canvas-chrome-center': `${islandLeft + islandWidth / 2}px`,
    '--canvas-chrome-width': `${islandWidth}px`,
  } as CSSProperties;

  return { layout, className, style, canvasRef, aiDrawerRef: measured.aiDrawerRef };
}
