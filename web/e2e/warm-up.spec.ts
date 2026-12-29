import { createServer } from 'node:http';
import type { AddressInfo } from 'node:net';
import { expect, test } from '@playwright/test';
import config from '../playwright.config';
import { warmUp } from './warmUp';

/** A page with a boot screen; `delay` ms pass before its script is answered, null for never. */
async function serve(delay: number | null) {
  const asked: string[] = [];
  const server = createServer((request, response) => {
    asked.push(request.url ?? '');
    if (request.url === '/main.js') {
      if (delay === null) return;
      setTimeout(() => response.writeHead(200, { 'content-type': 'text/javascript' }).end(
        "await fetch('/script-ran'); await fetch('/api/config'); document.getElementById('bn-boot').remove();",
      ), delay);
    } else {
      response.writeHead(200, { 'content-type': 'text/html' })
        .end('<div id="bn-boot"></div><script type="module" src="/main.js"></script>');
    }
  });
  await new Promise<void>(done => { server.listen(0, '127.0.0.1', done); });
  return {
    asked,
    url: `http://127.0.0.1:${(server.address() as AddressInfo).port}/`,
    close: () => new Promise<void>(done => { server.close(() => done()); server.closeAllConnections(); }),
  };
}

test('waits until the script of a slow server has run, and asks no backend', async () => {
  const site = await serve(2000);
  try {
    expect(await warmUp(site.url, 25_000)).toBe(true);
    expect(site.asked).toContain('/script-ran');
    expect(site.asked).not.toContain('/api/config');
  } finally { await site.close(); }
});

test('gives up at its limit without failing the run', async () => {
  const site = await serve(null);
  try {
    expect(await warmUp(site.url, 1500)).toBe(false);
  } finally { await site.close(); }
});

test('does not fail the run when nothing listens', async () => {
  const site = await serve(null);
  await site.close();
  expect(await warmUp(site.url, 10_000)).toBe(false);
});

test('runs once before the browser tests', () => {
  expect(config.globalSetup).toBe('./e2e/warmUp.ts');
});
