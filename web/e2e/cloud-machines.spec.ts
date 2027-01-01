import type { Page, TestInfo } from '@playwright/test';
import { catalog, expect, test } from './fixtures';

// The machines of a cloud run in the Cloud compute panel, as the website names
// them. Every request is intercepted, so no machine is started.

const config = {
  editorMode: true,
  user: { id: 'u-machines', name: 'Ada', email: 'ada@example.test' },
  team: { id: 'team-machines', name: 'Lab' },
  accountUrl: 'https://bionodulo.example', clerkPublishableKey: null,
};
const trim = (threads: number) => ({
  id: 'wf-trim', name: 'Trim reads', description: '', updatedAt: '2026-10-14T00:00:00Z',
  definition: { version: '2.0', app: 'bionodulo', edges: [], groups: [], outputs: {}, parameters: [],
    nodes: [{ id: 'trim', type: 'adapter_removal', position: [0, 0], params: { threads } }] },
});
const SIZES = [
  [2, 8], [2, 16], [4, 16], [4, 32], [6, 24], [6, 48], [8, 32], [8, 64], [12, 48], [12, 96], [16, 64], [16, 128], [20, 80],
  [24, 96], [20, 160], [24, 192], [32, 128], [32, 256], [64, 256], [64, 512], [96, 384], [96, 768], [128, 512], [128, 1024],
];
const rates = {
  creditPerVcpuSecond: 0.00127, creditPerGbSecond: 0.000195,
  gpu: { creditPerSecondPerGpu: 0.025, minVcpu: 4, maxVcpu: 64, minRamGb: 16, maxRamGb: 256, maxGpuCount: 4 },
};
const perHour = ([vcpu, ramGb]: number[]) => Math.round(Math.max(vcpu * 0.00127, ramGb * 0.000195) * 3600);

/** A signed-in cloud editor with one workflow; `named: false` is a website from before it named its machines. */
function cloud(plan: 'free' | 'team', threads: number, { named = true } = {}) {
  const inPlan = (size: number[]) => plan === 'team' || size[1] <= 16;
  const caps = plan === 'team' ? { maxRamGb: 1024, maxVcpu: 128 } : { maxRamGb: 16, maxVcpu: 4 };
  const row = trim(threads);
  return {
    '/config': config,
    '/me': { success: true, data: { ...config.user, team: config.team } },
    '/billing/credits': { plan, remaining: 180, monthlyCredits: 200, usedCredits: 20, percentUsed: 10 },
    '/billing/estimate': {
      allowed: true, plan, rates, creditsPerHour: 11, vcpu: 2, ramGb: 16, gpuCount: null,
      caps: { ...caps, allowsCustom: true, allowedProfiles: ['gpu'] },
      ...(named ? { machines: SIZES.map(size => ({ vcpu: size[0], ramGb: size[1], creditsPerHour: perHour(size), inPlan: inPlan(size) })) } : {}),
    },
    '/workflows': { success: true, data: [row] },
    '/workflows/wf-trim': { success: true, data: row },
    '/object_info': { adapter_removal: catalog.adapter_removal },
  };
}

const openPanel = (page: Page, name = /^Cloud compute/) => page.locator('nav.left-rail').getByRole('button', { name }).click();
const panel = (page: Page) => page.locator('.rail-panel');

/** A picture at both widths; nothing in the panel is cut or wider than it. */
async function pictures(page: Page, info: TestInfo, name: string) {
  for (const width of [1280, 700]) {
    await page.setViewportSize({ width, height: 800 });
    await expect(panel(page)).toBeVisible();
    expect(await panel(page).locator('.rail-panel-body').evaluate(body => {
      const edge = body.getBoundingClientRect().left + body.clientWidth;
      return [...body.querySelectorAll('label, label span, [role="status"]')]
        .filter(part => part.scrollWidth > part.clientWidth + 1 && getComputedStyle(part).display !== 'inline' || part.getBoundingClientRect().right > edge)
        .map(part => part.textContent);
    })).toEqual([]);
    await page.screenshot({ path: info.outputPath(`${name}-${width}.png`) });
  }
  await page.setViewportSize({ width: 1280, height: 800 });
}

test('a workflow gets the machine that covers it, and the panel says when that is larger', async ({ editorHost, page }, info) => {
  test.setTimeout(90_000);
  editorHost.api(cloud('free', 3));
  await editorHost.open();
  await openPanel(page);
  await expect(panel(page).getByRole('status')).toHaveText('Needs 3 vCPU, 12 GB: the next machine is 4 vCPU, 16 GB.');
  await expect(panel(page).getByRole('radio')).toHaveCount(3);
  await expect(panel(page).getByRole('radio', { name: '4 vCPU, 16 GB, 18 credits / hr' })).toBeChecked();
  await expect(panel(page)).toContainText('Free plan is capped at 4 vCPU / 16 GB. Upgrade to use larger machines.');
  await pictures(page, info, 'free-next-machine');

  // By hand, with the keyboard: the machine before it, and the note is gone.
  await panel(page).getByRole('radio', { name: /^4 vCPU, 16 GB/ }).press('ArrowUp');
  await expect(panel(page).getByRole('radio', { name: '2 vCPU, 16 GB, 11 credits / hr' })).toBeChecked();
  await expect(panel(page).getByRole('status')).toBeEmpty();
  expect(await page.evaluate(() => localStorage.getItem('bionodulo.cloud.computeSpec'))).toBe('{"kind":"custom","vcpu":2,"ramGb":16}');
});

test('a paid plan chooses among every machine, in Spanish too, and keeps a size of an earlier session', async ({ editorHost, page }, info) => {
  test.setTimeout(120_000); // Two full loads.
  editorHost.api(cloud('team', 8));
  editorHost.beforeLoad(target => target.addInitScript(() => {
    if (localStorage.getItem('bionodulo.cloud.computeSpec')) return;
    localStorage.setItem('bionodulo.cloud.computeSpec', '{"kind":"custom","vcpu":2,"ramGb":17}');
    localStorage.setItem('bionodulo.cloud.computeAuto', 'false');
  }));
  await editorHost.open();
  await openPanel(page);
  await expect(panel(page).getByRole('radio')).toHaveCount(24);
  await expect(panel(page).getByRole('status')).toHaveText('You chose 2 vCPU, 17 GB: the next machine is 4 vCPU, 32 GB.');
  await expect(panel(page).getByRole('radio', { name: '4 vCPU, 32 GB, 22 credits / hr' })).toBeChecked();
  await pictures(page, info, 'paid-earlier-size');

  const largest = panel(page).getByRole('radio', { name: '128 vCPU, 1024 GB, 719 credits / hr' });
  await largest.check();
  await expect(largest).toBeInViewport();
  await pictures(page, info, 'paid-largest');

  await page.addInitScript(() => localStorage.setItem('bionodulo.language', 'es'));
  await page.reload();
  await page.locator('#bn-boot').waitFor({ state: 'detached' });
  await openPanel(page, /^Cómputo en la nube/);
  await expect(panel(page).getByRole('radio', { name: /^128 vCPU, 1024 GB, 719 créditos/ })).toBeChecked();
  await panel(page).getByRole('button', { name: 'Usar automático' }).click();
  await expect(panel(page).getByRole('radio', { name: '8 vCPU, 32 GB, 37 créditos / h' })).toBeChecked();
  await pictures(page, info, 'maquinas');
});

test('a website that names no machines leaves the sliders', async ({ editorHost, page }, info) => {
  editorHost.api(cloud('team', 3, { named: false }));
  await editorHost.open();
  await openPanel(page);
  await expect(panel(page).locator('input[type="range"]')).toHaveCount(3);
  await expect(panel(page).getByRole('radio')).toHaveCount(0);
  await expect(panel(page)).toContainText('3 vCPU / 12 GB');
  await expect(panel(page).getByRole('status')).toBeEmpty();
  await pictures(page, info, 'older-website');
});
