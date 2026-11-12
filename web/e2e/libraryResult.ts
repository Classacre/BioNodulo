import { expect, type Locator, type Page } from '@playwright/test';

/**
 * The Nodes panel row of a node, once it is in the DOM. The list is windowed:
 * only the rows in and near its visible part exist, so the list is walked a
 * screen at a time from the top until the row mounts. The list follows a
 * typed query a moment after the input does and is aria-busy until then, so
 * a row of the previous query's list is never taken for the answer.
 */
export async function libraryResult(page: Page, id: string): Promise<Locator> {
  const selector = `[id="node-library-result-${id.replace(/[^a-zA-Z0-9_-]/g, '-')}"]`;
  const list = page.locator('.node-library-results');
  await expect(async () => {
    const found = await list.evaluate(async (element, rowSelector) => {
      const frames = () => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
      const reveal = async () => {
        if (element.querySelector(rowSelector)) return true;
        element.scrollTop = 0;
        await frames();
        for (;;) {
          if (element.querySelector(rowSelector)) return true;
          const before = element.scrollTop;
          element.scrollTop = before + element.clientHeight;
          await frames();
          if (element.scrollTop !== before) continue;
          // A long result list ends in a "Show all" row; the rest follows it.
          const showAll = element.querySelector<HTMLButtonElement>('.node-library-show-all');
          if (!showAll) return false;
          showAll.click();
          await frames();
        }
      };
      if (element.getAttribute('aria-busy') === 'true' || !(await reveal())) return false;
      // Right after the results change the list scrolls its new keyboard-active
      // row into view, which can unmount a row found a moment earlier.
      await frames();
      return element.getAttribute('aria-busy') !== 'true' && element.querySelector(rowSelector) !== null;
    }, selector);
    expect(found, `${id} in the node library`).toBe(true);
  }).toPass({ timeout: 15_000 });
  return page.locator(selector).first();
}
