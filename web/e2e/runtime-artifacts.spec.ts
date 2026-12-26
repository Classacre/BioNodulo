import type { Request } from '@playwright/test';
import { expect, test } from './fixtures';

const checkpointManifest = {
  exists: true,
  manifest_path: '/workspace/checkpoints/checkpoint_manifest.json',
  manifest: {
    checkpoints: {
      '/workspace/checkpoints/after_qc.json': {
        checkpoint_name: 'after_qc',
        checkpoint_path: '/workspace/checkpoints/after_qc.json',
        node_id: 'qc-node',
        run_id: 'run-42',
      },
    },
  },
};

const pauseRequests = {
  pause_requests_dir: '/workspace/pause_requests',
  count: 1,
  review_decision_supported: true,
  engine_pause_supported: true,
  pause_note: 'Review request decisions and executor-level blocking pause/resume are supported.',
  errors: [],
  pause_requests: [
    {
      pause_file: '/workspace/pause_requests/manual-review.json',
      node_id: 'manual-review',
      message: 'Review QC metrics',
      status: 'waiting',
      engine_pause_supported: true,
    },
  ],
};

const workflowTriggers = {
  trigger_dir: '/workspace/workflow_triggers',
  count: 1,
  errors: [],
  triggers: [
    {
      trigger_file: '/workspace/workflow_triggers/nightly.json',
      trigger_type: 'schedule',
      target_workflow: 'Nightly QC workflow',
      status: 'active',
    },
  ],
};

test.beforeEach(({ editorHost }) => {
  editorHost.api({
    '/object_info': {},
    '/checkpoints/manifest': checkpointManifest,
    '/pause_requests': (request: Request) => (request.method() === 'GET' ? pauseRequests : {}),
    '/workflow_triggers': (request: Request) => (request.method() === 'GET' ? workflowTriggers : {}),
    '/checkpoints/resolve': {
      found: true,
      manifest_path: checkpointManifest.manifest_path,
      checkpoint: checkpointManifest.manifest.checkpoints['/workspace/checkpoints/after_qc.json'],
    },
    '/workflow_triggers/evaluate': {
      trigger_dir: workflowTriggers.trigger_dir,
      due_schedule_triggers: workflowTriggers.triggers,
      due_schedule_count: 1,
      due_file_watch_triggers: [],
      due_file_watch_count: 0,
      // Required: the validator calls requireArray on submitted_runs, so
      // omitting it threw ApiValidationError, the evaluation state was never
      // set, and the counts silently never rendered.
      submitted_runs: [],
      errors: [],
      scheduler_runner_contract_supported: true,
      file_watch_runner_contract_supported: true,
      run_submission_supported: false,
    },
    '/pause_requests/resolve': {
      pause_request: {
        ...pauseRequests.pause_requests[0],
        status: 'approved',
        approved: true,
      },
    },
  });
});

test('runtime artifacts panel exposes checkpoints, pause requests, and workflow triggers', async ({ editorHost, page }) => {
  const resolvedPauseRequests: unknown[] = [];
  let checkpointResolveUrl = '';
  let triggerEvaluationRequested = false;

  page.on('request', request => {
    const url = request.url();
    if (url.includes('/api/checkpoints/resolve')) checkpointResolveUrl = url;
    if (url.includes('/api/workflow_triggers/evaluate')) triggerEvaluationRequested = true;
    if (url.includes('/api/pause_requests/resolve')) {
      resolvedPauseRequests.push(request.postDataJSON());
    }
  });

  await editorHost.open();
  // The panel is one of the rail's More menu.
  await page.locator('nav.left-rail').getByRole('button', { name: 'More panels' }).click();
  await page.getByRole('menu', { name: 'More panels' }).getByRole('menuitem', { name: 'Runtime artifacts' }).click();

  await expect(page.getByRole('heading', { name: 'Checkpoints' })).toBeVisible();
  await expect(page.getByText('1 checkpoint')).toBeVisible();
  await expect(page.getByText('after_qc')).toBeVisible();
  await expect(page.getByText('qc-node')).toBeVisible();

  await expect(page.getByRole('heading', { name: 'Pause requests' })).toBeVisible();
  await expect(page.getByText('Review QC metrics')).toBeVisible();
  await expect(page.getByText('manual-review · waiting')).toBeVisible();
  await expect(page.getByText('Blocking pause available')).toBeVisible();

  await expect(page.getByRole('heading', { name: 'Workflow triggers' })).toBeVisible();
  await expect(page.getByText('Nightly QC workflow')).toBeVisible();
  await expect(page.getByText('schedule · active')).toBeVisible();

  await page.getByRole('button', { name: 'Resume next run from here: after_qc' }).click();
  await expect(page.getByText('Resolved checkpoint')).toBeVisible();
  await expect(page.getByText('/workspace/checkpoints/after_qc.json')).toBeVisible();
  expect(checkpointResolveUrl).toContain('checkpoint_name=after_qc');

  await page.getByRole('button', { name: 'Evaluate triggers' }).click();
  await expect(page.getByText('1 schedule trigger due')).toBeVisible();
  await expect(page.getByText('0 file-watch triggers due')).toBeVisible();
  expect(triggerEvaluationRequested).toBe(true);

  await page.getByRole('button', { name: 'Approve manual-review' }).click();
  await expect.poll(() => resolvedPauseRequests.length).toBe(1);
  expect(resolvedPauseRequests[0]).toMatchObject({
    action: 'approve',
    node_id: 'manual-review',
    pause_file: '/workspace/pause_requests/manual-review.json',
  });
});
