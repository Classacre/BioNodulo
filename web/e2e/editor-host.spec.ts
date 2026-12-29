import type { WebSocketRoute } from '@playwright/test';
import { expect, test } from './fixtures';

test('a /ws route registered before load delivers run events to the editor', async ({ editorHost, page }) => {
  let socket: WebSocketRoute | undefined;
  editorHost.beforeLoad(target => target.routeWebSocket(url => url.pathname === '/ws', ws => { socket = ws; }));
  await editorHost.open();
  await expect(page.getByRole('button', { name: /^Run workflow/ })).toBeVisible();
  await expect.poll(() => socket !== undefined).toBe(true);

  socket!.send(JSON.stringify({
    type: 'log',
    data: { run_id: 'routed-run', node_id: 'engine', level: 'info', message: 'ROUTED_WS_FRAME' },
  }));
  await page.locator('nav.left-rail').getByRole('button', { name: /^Console/ }).click();
  const logs = page.locator('.bottom-console');
  await logs.getByRole('button', { name: 'Expand All', exact: true }).click();
  await expect(logs).toContainText('ROUTED_WS_FRAME');
});
