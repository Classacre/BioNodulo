// How high the workbench is in the frame a chat shows it in. The editor fills
// whatever height it is given and has none of its own, so measuring the page,
// as autoResize of the MCP Apps SDK does, asks the chat for almost nothing.
// This says a height instead (ui/notifications/size-changed).
import type { App, McpUiHostContext } from '@modelcontextprotocol/ext-apps';
import { logError } from '../state/logging';

/** High enough for the canvas, the rail and an open panel, in pixels. */
export const WORKBENCH_HEIGHT = 640;

const pixels = (value: unknown): number | undefined =>
  typeof value === 'number' && Number.isFinite(value) && value >= 1 ? Math.floor(value) : undefined;

/**
 * The height to ask for in a chat that says this about itself, and whether the
 * chat has fixed it. Undefined where the size is the chat's alone: full size,
 * and picture in picture.
 */
export function heightFor(context: McpUiHostContext | undefined): { height: number; fixed: boolean } | undefined {
  if (context?.displayMode && context.displayMode !== 'inline') return undefined;
  const container: { height?: unknown; maxHeight?: unknown } = context?.containerDimensions ?? {};
  const fixed = pixels(container.height);
  if (fixed) return { height: fixed, fixed: true };
  return { height: Math.min(WORKBENCH_HEIGHT, pixels(container.maxHeight) ?? WORKBENCH_HEIGHT), fixed: false };
}

/**
 * Asks the chat for the height. Call the result once the app is connected and
 * after every change of the chat's context.
 *
 * A chat may answer a size with a new context. That answer never leads to
 * another message: a height the chat fixes is said once at the opening and once
 * after each return from full size, and a limit only when it calls for a height
 * that is neither the last one asked for nor the one the frame has.
 */
export function createHeightRequest(app: Pick<App, 'getHostContext' | 'sendSizeChanged'>): () => void {
  let opened = false;
  let asked: number | undefined;
  return () => {
    const wanted = heightFor(app.getHostContext());
    const page = document.documentElement.style;
    // hostSize.css gives the page this height while the frame is still too low to use.
    if (wanted && !wanted.fixed) page.setProperty('--chat-height', `${wanted.height}px`);
    else page.removeProperty('--chat-height');

    if (!wanted) {
      // Back from full size the frame may be small again, so the next height is asked for whatever it is.
      opened = false;
      asked = undefined;
      return;
    }
    const { height, fixed } = wanted;
    const ask = fixed ? !opened : asked === undefined || (height !== asked && height !== window.innerHeight);
    opened = true;
    asked = height;
    if (ask) {
      app.sendSizeChanged({ width: window.innerWidth, height }).catch((error: unknown) => logError('mcp.size', error));
    }
  };
}
