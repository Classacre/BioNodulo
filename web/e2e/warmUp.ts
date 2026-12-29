import { chromium, type Browser, type FullConfig } from '@playwright/test';

/**
 * Opens the editor once and waits until it has booted, so that Vite has
 * compiled it before the first test: on a busy machine that alone can take
 * longer than a test may. Every /api request is answered with {} and /ws stays
 * silent, so no backend is needed.
 *
 * Whatever goes wrong here (no Chromium, no answer, the limit) is one line of
 * output and false: the tests give the verdict, also for a run in another
 * browser.
 */
export async function warmUp(url: string, limit: number): Promise<boolean> {
  const started = Date.now();
  const left = () => Math.max(1, limit - (Date.now() - started));
  let browser: Browser | undefined;
  try {
    browser = await chromium.launch({ timeout: left() });
    const page = await browser.newPage();
    await page.route(target => target.pathname.startsWith('/api/'), route => route.fulfill({
      status: 200, contentType: 'application/json', body: '{}',
    }));
    await page.routeWebSocket(target => target.pathname.startsWith('/ws'), () => {});
    await page.goto(url, { waitUntil: 'commit', timeout: left() });
    // What the fixtures call booted: the app has removed its boot screen.
    await page.locator('#bn-boot').waitFor({ state: 'detached', timeout: left() });
    console.log(`The editor was opened once before the tests (${Date.now() - started} ms).`);
    return true;
  } catch (error) {
    console.log(`The editor could not be opened before the tests, they start without it: ${String(error).split('\n')[0]}`);
    return false;
  } finally {
    await browser?.close().catch(() => {});
  }
}

export default async function globalSetup(config: FullConfig): Promise<void> {
  const url = config.projects[0]?.use.baseURL;
  if (url) await warmUp(url, 120_000);
}
