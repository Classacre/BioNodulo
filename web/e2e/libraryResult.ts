import { expect, type Locator, type Page } from '@playwright/test';

/**
 * The Nodes panel row of a node, once it is in the DOM. The list is windowed:
 * only the rows in and near its visible part exist, so the list is walked a
 * screen at a time from the top until the row mounts. Retried, because the
 * list follows a typed query a moment after the input does.
 */
export async function libraryResult(page: Page, id: string): Promise<Locator> {
  const selector = `[id="node-library-result-${id.replace(/[^a-zA-Z0-9_-]/g, '-')}"]`;
  const list = page.locator('.node-library-results');
  await expect(async () => {
    const found = await list.evaluate(async (element, rowSelector) => {
      const frames = () => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
      if (element.querySelector(rowSelector)) return true;
      element.scrollTop = 0;
      await frames();
      for (;;) {
        if (element.querySelector(rowSelector)) return true;
        const before = element.scrollTop;
        element.scrollTop = before + element.clientHeight;
        await frames();
        if (element.scrollTop === before) return false;
      }
    }, selector);
    expect(found, `${id} in the node library`).toBe(true);
  }).toPass({ timeout: 15_000 });
  return page.locator(selector).first();
}
