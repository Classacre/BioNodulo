import type { Request } from '@playwright/test';
import { expect, test } from './fixtures';

// Browser-to-API contract only. Every API request is intercepted; no job is run.
const objectInfo = {
  note: {
    name: 'note', display_name: 'Note', category: 'Utility', visual_only: true,
    input: { required: { text: ['STRING', { default: '' }] } }, output: [], output_name: [],
  },
  constant: {
    name: 'constant', display_name: 'Constant', category: 'Utility',
    input: { required: {} }, output: ['STRING'], output_name: ['value'],
  },
};
// Run needs a step to run: the workflow is one step with nothing to set.
const workflow = {
  version: '2.0', app: 'bionodulo', name: 'Readiness', description: '', groups: [], edges: [],
  nodes: [{ id: 'constant_0', type: 'constant', position: [0, 0], params: {} }],
};

// What a press of Run does with the dependency report: a ready report runs at
// once; one that is not ready asks once (Install and run, Run anyway, Cancel);
// a report that could not be had runs nothing.
const scenarios: Array<{
  name: string; envReady: boolean; executionReady?: boolean; answer?: 'Cancel' | 'Run anyway'; submit: boolean; resolveFails?: boolean;
}> = [
  { name: 'backend permits host execution without an isolated environment', envReady: false, executionReady: true, submit: true },
  { name: 'backend blocks execution even when an environment exists: Run asks, Cancel runs nothing', envReady: true, executionReady: false, answer: 'Cancel', submit: false },
  { name: 'legacy ready environment remains supported', envReady: true, executionReady: undefined, submit: true },
  { name: 'legacy unready environment asks first, Cancel runs nothing', envReady: false, executionReady: undefined, answer: 'Cancel', submit: false },
  { name: 'an unready environment runs anyway when the person says so', envReady: false, executionReady: false, answer: 'Run anyway', submit: true },
  { name: 'failed dependency check cannot submit a run', envReady: false, submit: false, resolveFails: true },
];
for (const scenario of scenarios) {
  test(scenario.name, async ({ editorHost, page }) => {
    let submissions = 0;
    const resolve = {
      missing_nodes: [], missing_executables: [], missing_packages: [], missing_r_packages: [],
      required_packages: [], env_id: 'fixture-env', env_ready: scenario.envReady,
      execution_ready: scenario.executionReady, installable: true, errors: [],
      has_issues: false, summary: scenario.submit ? 'Ready.' : 'workflow environment is not installed',
    };
    editorHost.api({
      '/object_info': objectInfo,
      '/workflow_templates': { templates: [{
        id: 'readiness', name: 'Readiness', filename: 'readiness.json', description: '', category: 'Testing', tags: [], tools: [], node_count: 1,
      }] },
      '/workflow_templates/readiness.json': workflow,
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
    await editorHost.open('/?template=readiness');
    await expect(page.locator('.react-flow__node')).toHaveCount(1);
    // This contract assumes a healthy editor registry. An empty catalog is an
    // actual bootstrap failure whose separate notification wins the peek slot.
    await page.locator('nav.left-rail').getByRole('button', { name: /^Nodes/ }).click();
    await expect(page.getByText('2 nodes available', { exact: true })).toBeVisible();
    await page.getByTitle('Close nodes').click();
    await page.getByRole('button', { name: /^Run workflow/ }).click();
    if (scenario.answer) {
      // An environment that is there but not ready to run in is not called "not installed".
      const title = scenario.envReady ? "This workflow's environment is not ready to run in" : "This workflow's environment is not installed";
      const question = page.getByRole('alertdialog', { name: title });
      await expect(question).toBeVisible();
      await expect(question.getByRole('button')).toHaveText(['Cancel', 'Run anyway', 'Install and run']);
      await question.getByRole('button', { name: scenario.answer }).click();
      await expect(question).toBeHidden();
    }
    if (scenario.submit) {
      await expect.poll(() => submissions).toBe(1);
    } else {
      if (scenario.resolveFails) {
        await expect(page.locator('.island-peek-title')).toContainText('Could not check workflow dependencies. Try again before running.');
      }
      // A moment for a run that should not start to show itself.
      await page.waitForTimeout(300);
      expect(submissions).toBe(0);
    }
  });
}
