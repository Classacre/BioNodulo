import type { Request } from '@playwright/test';
import { expect, test } from './fixtures';

// Browser-to-API contract only. Every API request is intercepted; no job is run.
const objectInfo = {
  note: {
    name: 'note', display_name: 'Note', category: 'Utility', visual_only: true,
    input: { required: { text: ['STRING', { default: '' }] } }, output: [], output_name: [],
  },
};

const scenarios: Array<{
  name: string; envReady: boolean; executionReady?: boolean; submit: boolean; resolveFails?: boolean;
}> = [
  { name: 'backend permits host execution without an isolated environment', envReady: false, executionReady: true, submit: true },
  { name: 'backend blocks execution even when an environment exists', envReady: true, executionReady: false, submit: false },
  { name: 'legacy ready environment remains supported', envReady: true, executionReady: undefined, submit: true },
  { name: 'legacy unready environment remains blocked', envReady: false, executionReady: undefined, submit: false },
  { name: 'failed dependency check cannot submit a run', envReady: false, submit: false, resolveFails: true },
];
for (const scenario of scenarios) {
  test(scenario.name, async ({ editorHost, page }) => {
    let submissions = 0;
    const reason = scenario.resolveFails
      ? 'Could not check workflow dependencies. Try again before running.'
      : 'Install the required workflow environment before running.';
    const resolve = {
      missing_nodes: [], missing_executables: [], missing_packages: [], missing_r_packages: [],
      required_packages: [], env_id: 'fixture-env', env_ready: scenario.envReady,
      execution_ready: scenario.executionReady, installable: true, errors: [],
      has_issues: !scenario.submit, summary: scenario.submit ? 'Ready.' : reason,
    };
    editorHost.api({
      '/object_info': objectInfo,
      '/manager/resolve': resolve,
      '/runs': (request: Request) => {
        if (request.method() !== 'POST') return {};
        submissions += 1;
        return { run_id: 'intercepted-preview', status: 'dry_run', execution_order: [] };
      },
    });
    // The shared host answers every path with 200; the dependency check fails with a 503.
    if (scenario.resolveFails) {
      editorHost.beforeLoad(target => target.route(url => url.pathname === '/api/manager/resolve', route => route.fulfill({
        status: 503, contentType: 'application/json', body: JSON.stringify(resolve),
      })));
    }
    await editorHost.open();
    // This contract assumes a healthy editor registry. An empty catalog is an
    // actual bootstrap failure whose separate notification wins the peek slot.
    await page.locator('nav.left-rail').getByRole('button', { name: /^Nodes/ }).click();
    await expect(page.getByText('1 node available', { exact: true })).toBeVisible();
    await page.getByTitle('Close nodes').click();
    await page.getByRole('button', { name: /^Run workflow/ }).click();
    if (scenario.submit) {
      await expect.poll(() => submissions).toBe(1);
    } else {
      await expect(page.getByText(reason, { exact: true }).first()).toBeVisible();
      expect(submissions).toBe(0);
    }
  });
}
