import { useLayoutEffect, useState } from 'react';
import type { EditorBounds } from '../state/layoutAtoms';

function sameBounds(a: EditorBounds, b: EditorBounds): boolean {
  return a.windowWidth === b.windowWidth && a.width === b.width && a.height === b.height;
}

/**
 * Measures what the shell's layout is derived from: the window's width, the
 * canvas area (`canvas`, the shell's own element) and the AI drawer's width.
 * Nothing is opened or closed here; what fits is decided from the numbers.
 */
export function useResponsiveEditorLayout(canvas: HTMLElement | null) {
  const [bounds, setBounds] = useState<EditorBounds>({
    windowWidth: window.innerWidth,
    width: Math.max(0, window.innerWidth - 64),
    height: Math.max(0, window.innerHeight - 76),
  });
  // The AI drawer reports its element through aiDrawerRef when it mounts,
  // which is after its code has loaded. Without a drawer on screen (loading,
  // popped out to a window) it takes no width.
  const [aiDrawer, aiDrawerRef] = useState<HTMLElement | null>(null);
  const [aiWidth, setAiWidth] = useState(0);

  useLayoutEffect(() => {
    if (!aiDrawer) setAiWidth(0);
    const measure = () => {
      const rect = canvas?.getBoundingClientRect();
      setBounds(value => {
        const next = { windowWidth: window.innerWidth, width: rect?.width ?? value.width, height: rect?.height ?? value.height };
        return sameBounds(value, next) ? value : next;
      });
      if (aiDrawer) setAiWidth(aiDrawer.getBoundingClientRect().width);
    };
    measure();
    const observer = new ResizeObserver(measure);
    if (canvas) observer.observe(canvas);
    if (aiDrawer) observer.observe(aiDrawer);
    window.addEventListener('resize', measure);
    return () => { observer.disconnect(); window.removeEventListener('resize', measure); };
  }, [canvas, aiDrawer]);

  return { bounds, aiWidth, aiDrawerRef };
}
