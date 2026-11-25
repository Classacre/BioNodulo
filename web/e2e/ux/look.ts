import { mkdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { expect, type Locator, type Page } from '@playwright/test';

/** The two window sizes every look-at screenshot is taken at. */
export const VIEWPORTS = [
  { width: 1440, height: 900 },
  { width: 1024, height: 700 },
] as const;

const OUT_ROOT = fileURLToPath(new URL('../../test-results/ux/', import.meta.url));

/**
 * Returns once the canvas view has settled: the transform of the view, the
 * box of the canvas and the shell's layout (its mode and the panel insets it
 * sets) are the same in two consecutive animation frames, after at least two
 * frames have passed. On a page without a canvas that is after the first
 * frames. `quietFrames` asks for that many unchanged frames in a row instead
 * of one, for a camera move that starts a few frames after its key press.
 * Fails when the view is still moving after `timeout` ms.
 */
export async function settled(page: Page, { quietFrames = 1, timeout = 5_000 } = {}): Promise<void> {
  const still = await page.evaluate(({ quiet: wanted, limit }) => new Promise<boolean>(resolve => {
    const started = performance.now();
    const state = () => {
      const view = document.querySelector<HTMLElement>('.react-flow__viewport');
      const canvas = document.querySelector('.react-flow')?.getBoundingClientRect();
      const shell = document.querySelector('.app-shell');
      return [
        view?.style.transform ?? '',
        canvas ? `${canvas.left},${canvas.top},${canvas.width},${canvas.height}` : '',
        shell ? `${shell.className} ${shell.getAttribute('style') ?? ''}` : '',
      ].join('|');
    };
    let frames = 0;
    let quiet = 0;
    let last = state();
    const tick = () => {
      frames += 1;
      const now = state();
      quiet = now === last ? quiet + 1 : 0;
      if (frames > 2 && quiet >= wanted) return resolve(true);
      if (performance.now() - started > limit) return resolve(false);
      last = now;
      requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  }), { quiet: quietFrames, limit: timeout });
  expect(still, `the canvas view was still moving after ${timeout} ms`).toBe(true);
}

/**
 * Sets the window size and returns once the view has settled. The canvas
 * keeps its centre when it changes size, in a ResizeObserver a frame or two
 * after the resize, so a position read at once can be off by half the change.
 * Specs resize through this once a page is open.
 */
export async function resizeTo(page: Page, size: { width: number; height: number }): Promise<void> {
  await page.setViewportSize(size);
  await settled(page);
}

/**
 * Saves `test-results/ux/<pkg>/<state>-<width>x<height>.png` at both
 * VIEWPORTS, then restores the page's own size. The images are for a person
 * to look at; what can be measured is asserted with the helpers below.
 */
export async function look(page: Page, pkg: string, state: string): Promise<void> {
  const dir = `${OUT_ROOT}${pkg}/`;
  mkdirSync(dir, { recursive: true });
  const original = page.viewportSize();
  for (const size of VIEWPORTS) {
    await resizeTo(page, size);
    await page.screenshot({ path: `${dir}${state}-${size.width}x${size.height}.png` });
  }
  if (original) await resizeTo(page, original);
}

interface Rect { x: number; y: number; width: number; height: number }

async function rectOf(locator: Locator): Promise<Rect> {
  const box = await locator.boundingBox();
  expect(box, `${locator} has no box (not rendered)`).not.toBeNull();
  return box as Rect;
}

function intersects(a: Rect, b: Rect): boolean {
  return a.x < b.x + b.width && b.x < a.x + a.width && a.y < b.y + b.height && b.y < a.y + a.height;
}

/** The two elements share no pixel. */
export async function expectNoOverlap(a: Locator, b: Locator): Promise<void> {
  const [ra, rb] = [await rectOf(a), await rectOf(b)];
  expect(intersects(ra, rb), `${a} ${JSON.stringify(ra)} overlaps ${b} ${JSON.stringify(rb)}`).toBe(false);
}

/** `inner` lies entirely within `outer` (half-pixel rounding allowed). */
export async function expectInside(inner: Locator, outer: Locator): Promise<void> {
  const [ri, ro] = [await rectOf(inner), await rectOf(outer)];
  const inside = ri.x >= ro.x - 0.5 && ri.y >= ro.y - 0.5
    && ri.x + ri.width <= ro.x + ro.width + 0.5 && ri.y + ri.height <= ro.y + ro.height + 0.5;
  expect(inside, `${inner} ${JSON.stringify(ri)} is not inside ${outer} ${JSON.stringify(ro)}`).toBe(true);
}

/**
 * The element shows all of its text: nothing scrolled away sideways, and its
 * content box is tall enough for one line, so descenders are not cut off.
 * Overflow checks alone miss the vertical case: a select or input whose padding
 * squeezes the line reports no overflow while painting a clipped glyph.
 */
export async function expectTextNotClipped(locator: Locator): Promise<void> {
  const box = await locator.evaluate(el => {
    const style = getComputedStyle(el);
    const fontSize = parseFloat(style.fontSize);
    // "normal" resolves to about 1.2 em for the UI fonts; a numeric value is exact.
    const lineHeight = style.lineHeight === 'normal' ? fontSize * 1.2 : parseFloat(style.lineHeight);
    return {
      scrollWidth: el.scrollWidth,
      clientWidth: el.clientWidth,
      contentHeight: el.clientHeight - parseFloat(style.paddingTop) - parseFloat(style.paddingBottom),
      lineHeight,
    };
  });
  expect(box.scrollWidth, `${locator} text is clipped (${box.scrollWidth} > ${box.clientWidth})`).toBeLessThanOrEqual(box.clientWidth + 1);
  expect(box.contentHeight, `${locator} line is clipped vertically (content ${box.contentHeight}px < line ${box.lineHeight}px)`)
    .toBeGreaterThanOrEqual(box.lineHeight - 0.5);
}

/**
 * WCAG contrast ratio of the element's text colour against the first opaque
 * background behind it, at least `minimum` (4.5 for body text, 3 for large).
 */
export async function expectContrast(locator: Locator, minimum: number): Promise<void> {
  const ratio = await locator.evaluate(el => {
    // rgb()/rgba() give 0-255 channels; color(srgb r g b / a), which is what a
    // color-mix() computes to, gives 0-1 channels.
    const parse = (value: string): [number, number, number, number] => {
      const srgb = value.match(/^color\(srgb\s+([^)]*)\)$/);
      if (srgb) {
        const [channels, alpha] = srgb[1].split('/');
        const [r, g, b] = channels.trim().split(/\s+/).map(channel => Number(channel) * 255);
        return [r, g, b, alpha === undefined ? 1 : Number(alpha)];
      }
      const parts = value.match(/[\d.]+/g)?.map(Number) ?? [0, 0, 0, 1];
      return [parts[0], parts[1], parts[2], parts[3] ?? 1];
    };
    const luminance = ([r, g, b]: number[]) => {
      const [lr, lg, lb] = [r, g, b].map(channel => {
        const c = channel / 255;
        return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
      });
      return 0.2126 * lr + 0.7152 * lg + 0.0722 * lb;
    };
    let background: [number, number, number, number] = [255, 255, 255, 1];
    for (let node: Element | null = el; node; node = node.parentElement) {
      const color = parse(getComputedStyle(node).backgroundColor);
      if (color[3] > 0.99) { background = color; break; }
    }
    const fg = parse(getComputedStyle(el).color);
    // Blend a translucent text colour over the background it sits on.
    const text = [0, 1, 2].map(i => fg[i] * fg[3] + background[i] * (1 - fg[3]));
    const [l1, l2] = [luminance(text), luminance(background)].sort((x, y) => y - x);
    return (l1 + 0.05) / (l2 + 0.05);
  });
  expect(ratio, `${locator} contrast ${ratio.toFixed(2)} < ${minimum}`).toBeGreaterThanOrEqual(minimum);
}

/**
 * Plays run events to the editor without a backend: every socket the app
 * opens to /ws receives `frames` (objects are sent as JSON). Register it
 * before the app connects, i.e. through editorHost.beforeLoad; it replaces the
 * fixture's silent socket.
 */
export async function sendRunEvents(page: Page, frames: readonly unknown[]): Promise<void> {
  await page.routeWebSocket(url => url.pathname.startsWith('/ws'), ws => {
    for (const frame of frames) ws.send(typeof frame === 'string' ? frame : JSON.stringify(frame));
  });
}
