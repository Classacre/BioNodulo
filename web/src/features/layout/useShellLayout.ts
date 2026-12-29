import { useLayoutEffect, useState, type CSSProperties } from 'react';
import { useAtomValue, useSetAtom } from 'jotai';
import { useResponsiveEditorLayout } from '../../hooks/useResponsiveEditorLayout';
import { useSetting } from '../../settings/store';
import { aiDrawerWidthAtom, editorBoundsAtom, focusModeAtom } from '../../state/layoutAtoms';
import { canvasChrome, canvasOverlaysAtom } from './canvasOverlays';
import { shellLayoutAtom, type ShellLayout } from './shellLayout';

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
  const overlays = useAtomValue(canvasOverlaysAtom);
  const { insets } = layout;
  const chrome = canvasChrome({
    freeWidth: Math.max(0, layout.bounds.width - insets.left - insets.right),
    height: layout.bounds.height,
    insetLeft: insets.left,
    showMinimap,
    canvasEmpty,
  });

  const className = [
    'app-shell',
    layout.mode === 'docked' ? 'docks-docked' : 'docks-overlay',
    focusMode ? 'focus-mode' : '',
    chrome.crowded ? 'canvas-crowded' : '',
    chrome.compact ? 'canvas-compact' : '',
    chrome.short ? 'canvas-short' : '',
    chrome.low ? 'canvas-low' : '',
    overlays.minimap !== 'bottom' ? `minimap-${overlays.minimap}` : '',
    overlays.islandYields ? 'island-yields' : '',
  ].filter(Boolean).join(' ');
  const style = {
    '--left-panel-inset': `${insets.left}px`,
    '--right-panel-inset': `${insets.right}px`,
    '--canvas-chrome-center': `${chrome.islandCentre}px`,
    '--canvas-chrome-width': `${chrome.islandWidth}px`,
    '--island-shift': `${overlays.islandShift}px`,
  } as CSSProperties;

  return { layout, className, style, canvasRef, aiDrawerRef: measured.aiDrawerRef };
}
