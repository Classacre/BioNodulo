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
 * Saves `test-results/ux/<pkg>/<state>-<width>x<height>.png` at both
 * VIEWPORTS, then restores the page's own size. The images are for a person
 * to look at; what can be measured is asserted with the helpers below.
 */
export async function look(page: Page, pkg: string, state: string): Promise<void> {
  const dir = `${OUT_ROOT}${pkg}/`;
  mkdirSync(dir, { recursive: true });
  const original = page.viewportSize();
  for (const size of VIEWPORTS) {
    await page.setViewportSize(size);
    // Two frames: one for the resize observers, one for what they re-render.
    await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
    await page.screenshot({ path: `${dir}${state}-${size.width}x${size.height}.png` });
  }
  if (original) await page.setViewportSize(original);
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

/** The element shows all of its text horizontally: nothing scrolled away or cut off. */
export async function expectTextNotClipped(locator: Locator): Promise<void> {
  const { scrollWidth, clientWidth } = await locator.evaluate(el => ({ scrollWidth: el.scrollWidth, clientWidth: el.clientWidth }));
  expect(scrollWidth, `${locator} text is clipped (${scrollWidth} > ${clientWidth})`).toBeLessThanOrEqual(clientWidth + 1);
}

/**
 * WCAG contrast ratio of the element's text colour against the first opaque
 * background behind it, at least `minimum` (4.5 for body text, 3 for large).
 */
export async function expectContrast(locator: Locator, minimum: number): Promise<void> {
  const ratio = await locator.evaluate(el => {
    const parse = (value: string): [number, number, number, number] => {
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
