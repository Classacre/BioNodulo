import { useLayoutEffect, type CSSProperties } from 'react';
import { useAtomValue, useSetAtom } from 'jotai';
import { useModalOpen, setModalOpen } from '../modals/modalRegistry';
import { useResponsiveEditorLayout } from '../../hooks/useResponsiveEditorLayout';
import { showCommentsAtom } from '../../state/uiAtoms';
import { aiDrawerWidthAtom, editorBoundsAtom, focusModeAtom, runsDrawerOpenAtom } from '../../state/layoutAtoms';
import { setCommentsOpen, setRunsDrawerOpen } from './layoutActions';
import { shellLayoutAtom, type ShellLayout } from './shellLayout';

const setAIDrawerOpen = (open: boolean) => setModalOpen('ai', open);

export interface ShellLayoutView {
  layout: ShellLayout;
  className: string;
  style: CSSProperties;
  /** Receives the AI drawer's element while it is on screen, for its width to be measured. */
  aiDrawerRef: (element: HTMLElement | null) => void;
}

/**
 * The shell's layout for this render. Measures the editor area and the AI
 * drawer, publishes the measurements for the layout to derive from, folds
 * drawers that no longer fit, and turns the result into the shell's class
 * names and CSS variables.
 */
export function useShellLayout({ consoleChromeFits }: { consoleChromeFits: boolean }): ShellLayoutView {
  const showAI = useModalOpen('ai');
  const runsOpen = useAtomValue(runsDrawerOpenAtom);
  const commentsOpen = useAtomValue(showCommentsAtom);
  const focusMode = useAtomValue(focusModeAtom);
  const measured = useResponsiveEditorLayout(
    { ai: showAI, runs: runsOpen, comments: commentsOpen },
    { ai: setAIDrawerOpen, runs: setRunsDrawerOpen, comments: setCommentsOpen },
  );

  const setBounds = useSetAtom(editorBoundsAtom);
  const setAiWidth = useSetAtom(aiDrawerWidthAtom);
  const { width, height, top, aiWidth } = measured;
  useLayoutEffect(() => {
    setBounds(bounds => (bounds.width === width && bounds.height === height && bounds.top === top
      ? bounds : { width, height, top }));
  }, [height, setBounds, top, width]);
  useLayoutEffect(() => {
    setAiWidth(showAI ? aiWidth : 0);
  }, [aiWidth, setAiWidth, showAI]);

  const layout = useAtomValue(shellLayoutAtom);
  const { console: consoleLayout } = layout;
  const className = [
    'app-shell',
    showAI ? 'ai-open' : '',
    commentsOpen ? 'comments-open' : '',
    runsOpen ? 'runs-drawer-open' : '',
    consoleLayout.open ? 'console-open' : '',
    focusMode ? 'focus-mode' : '',
    consoleLayout.width < 300 ? 'canvas-crowded' : '',
    consoleLayout.open && !focusMode && !consoleChromeFits ? 'console-chrome-hidden' : '',
  ].filter(Boolean).join(' ');
  const style = {
    '--right-panel-inset': `${consoleLayout.rightInset}px`,
    '--editor-content-top': `${top}px`,
    '--ai-panel-width': `${aiWidth}px`,
    '--left-panel-inset': `${consoleLayout.leftInset}px`,
    '--canvas-chrome-center': `${consoleLayout.leftInset + consoleLayout.width / 2}px`,
    '--canvas-chrome-width': `${consoleLayout.width}px`,
  } as CSSProperties;

  return { layout, className, style, aiDrawerRef: measured.aiDrawerRef };
}
