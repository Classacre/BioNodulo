import { test, expect } from './fixtures';

const URL1 = 'https://first-light.trycloudflare.com';
const URL2 = 'https://second-wind.trycloudflare.com';

test('sharing again after the tunnel died puts the new tunnel in the invite link', async ({ context, editorHost, page }) => {
  await context.addInitScript(() => {
    // A local session token: a JWT payload without expiry, checked against /auth/me below.
    localStorage.setItem('bionodulo_auth_token', `e30.${btoa(JSON.stringify({ sub: 'host-1' }))}.sig`);
    const copied: string[] = [];
    Object.defineProperty(window, '__copied', { value: copied });
    Object.defineProperty(navigator, 'clipboard', {
      configurable: true,
      value: { writeText: async (text: string) => { copied.push(text); } },
    });
  });

  // The backend owns a live tunnel when the first workflow is shared; it has died by the second share.
  let roomPublicUrl: string | null = URL1;
  let invites = 0;
  let tunnelRequests = 0;
  editorHost.api({
    '/auth/me': { user_id: 'host-1', name: 'Host' },
    '/collab/rooms': request => ({
      workflow_id: (request.postDataJSON() as { workflow_id: string }).workflow_id,
      invite_token: `invite-${++invites}`,
      role: 'editor',
      public_url: roomPublicUrl,
    }),
    '/collab/tunnel': () => {
      tunnelRequests += 1;
      return { public_url: URL2, provider: 'cloudflare', status: 'public', message: '' };
    },
  });
  await editorHost.open();
  const copied = () => page.evaluate(() => (window as unknown as { __copied: string[] }).__copied);
  const shareDialog = page.getByRole('dialog', { name: 'Share workflow' });

  await page.locator('.collab-badge').click();
  await page.getByRole('menuitem', { name: 'Create collaboration link' }).click();
  await expect(shareDialog).toBeVisible();
  await expect.poll(copied).toHaveLength(1);
  expect((await copied())[0]).toContain(encodeURIComponent(URL1));
  expect(tunnelRequests).toBe(0);
  await shareDialog.getByRole('button', { name: 'Close' }).first().click();
  await expect(shareDialog).toBeHidden();

  roomPublicUrl = null;
  await page.getByRole('button', { name: 'New workflow tab' }).click();
  await page.locator('.collab-badge').click();
  await page.getByRole('menuitem', { name: 'Share workflow' }).click();
  await shareDialog.getByRole('button', { name: 'Create link' }).click();

  await expect.poll(copied).toHaveLength(2);
  const second = (await copied())[1];
  expect(tunnelRequests).toBe(1);
  expect(second).toContain(encodeURIComponent(URL2));
  expect(second).not.toContain(encodeURIComponent(URL1));
  await expect(shareDialog).toContainText(`${URL2}/?workflow=`);
  await expect(shareDialog).not.toContainText(URL1);
});
