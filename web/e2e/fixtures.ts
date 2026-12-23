import { readFileSync } from 'node:fs';
import { test as base, expect, type Page, type Request } from '@playwright/test';

export interface CatalogEntry {
  display_name: string;
  category: string;
  description: string;
  search_aliases?: string[];
  input?: { required?: Record<string, unknown>; optional?: Record<string, unknown> };
  [key: string]: unknown;
}

// The shipped node catalogue, so specs exercise real metadata rather than a
// hand-written copy that drifts from the product.
export const catalog: Record<string, CatalogEntry> = JSON.parse(
  readFileSync(new URL('../../bionodulo/nodes/node_metadata.json', import.meta.url), 'utf8'),
);

/** A stubbed reply: a JSON body, or a function of the request that returns one. */
export type ApiReply = ((request: Request) => unknown) | object | string | number | boolean | null;

/** Stubbed endpoints keyed by their path below /api, e.g. '/config' for /api/config. */
export type ApiRoutes = Record<string, ApiReply>;

/** What a ready local host answers at boot. Any other /api path gets 200 {}. */
export const defaultApi: ApiRoutes = {
  '/config': { cloudMode: false, editorMode: false },
  '/settings': {},
  '/host_status': { ready: true, checks: {}, missing_required: [], missing_optional: [], message: 'ready' },
  '/object_info': catalog,
  '/workflow/validate': { valid: true, errors: [], warnings: [] },
  '/registry/nodes': { schema_version: 1, total: 34248 },
  '/queue': { pending: [], running: [] },
  '/history': { history: [] },
};

export interface EditorHost {
  /** Adds or replaces stubbed endpoints for the rest of this test. */
  api(routes: ApiRoutes): void;
  /**
   * Registers setup that must exist before the app document loads, such as
   * page.routeWebSocket for /ws or extra page.route handlers. Fixtures built on
   * this one call it during their own setup, ahead of the spec's open().
   */
  beforeLoad(setup: (page: Page) => unknown): void;
  /**
   * The frame the engine sends first on /ws: the snapshot of its queue, here
   * the '/queue' stub. The fixture's own socket sends it; a spec that routes
   * /ws itself sends it when it stubs a queue.
   */
  snapshot(): string;
  /** Runs the pending beforeLoad setup, loads the editor and waits until it has booted. */
  open(path?: string): Promise<void>;
}

/**
 * A browser-only editor host: English UI, every /api request answered from a
 * route table, and /ws accepted and silent after the queue's snapshot, so a spec needs neither the Python
 * backend nor network access.
 */
export const test = base.extend<{ editorHost: EditorHost }>({
  editorHost: async ({ context, page }, use) => {
    await context.addInitScript(() => {
      localStorage.setItem('bionodulo.language', 'en');
      localStorage.setItem('bionodulo.settings', '{}');
    });

    const routes: ApiRoutes = { ...defaultApi };
    await page.route(url => url.pathname.startsWith('/api/'), async route => {
      const request = route.request();
      const reply = routes[new URL(request.url()).pathname.slice('/api'.length)] ?? {};
      const body = typeof reply === 'function' ? await (reply as (request: Request) => unknown)(request) : reply;
      await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) });
    });
    // Registered first, so a later page.routeWebSocket for the same URL wins.
    const snapshot = () => JSON.stringify({ type: 'snapshot', v: 1, data: { timestamp: new Date().toISOString(), queue: routes['/queue'] } });
    await page.routeWebSocket(url => url.pathname.startsWith('/ws'), ws => {
      if (new URL(ws.url()).pathname === '/ws') ws.send(snapshot());
    });

    const pending: Array<(page: Page) => unknown> = [];
    await use({
      api: overrides => { Object.assign(routes, overrides); },
      beforeLoad: setup => { pending.push(setup); },
      snapshot,
      open: async (path = '/') => {
        for (const setup of pending.splice(0)) await setup(page);
        await page.goto(path, { waitUntil: 'domcontentloaded' });
        // The app removes its boot screen once the shell is mounted. A cold
        // Vite server can take longer than one assertion timeout to get there,
        // so specs start from a booted editor instead of racing the loader.
        await page.locator('#bn-boot').waitFor({ state: 'detached' });
      },
    });
  },
});

export { expect };
