import type { Request } from '@playwright/test';
import { expect, test } from './fixtures';

const entry = (index: number) => ({
  node_id: `biotools_${index}`,
  accession: `tool-${index}`,
  name: `Tool ${index}`,
  description: `Reference definition for tool ${index}`,
  tool_types: ['Command-line tool'],
  topics: [], operations: [],
  execution_status: 'definition_only',
  blockers: ['No verified execution binding'],
  reference_url: `https://bio.tools/tool-${index}`,
  linked_node_ids: [], runnable_node_ids: [],
});

function registryPage(request: Request) {
  const url = new URL(request.url());
  const query = url.searchParams.get('q') ?? '';
  const offset = Number(url.searchParams.get('offset') ?? 0);
  const all = Array.from({ length: 85 }, (_, index) => entry(index));
  const matching = all.filter(item => `${item.accession} ${item.name}`.toLowerCase().includes(query.toLowerCase()));
  return { schema_version: 1, total: 85, matched_count: matching.length, offset, limit: 40,
    snapshot: { records: 85, sha256: 'test-digest', updated_at: '2026-09-24T00:00:00Z' },
    entries: matching.slice(offset, offset + 40) };
}

test.beforeEach(async ({ editorHost, page }) => {
  editorHost.api({ '/registry/nodes': registryPage });
  await page.route('**/api/object_info/biotools_*', async route => {
    const nodeId = new URL(route.request().url()).pathname.split('/').at(-1)!;
    const index = nodeId.split('_').at(-1);
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({
      name: nodeId, display_name: `Tool ${index}`, category: 'bio.tools',
      description: 'Reference only', input: { required: {}, optional: {} }, output: [], output_name: [],
      registry_origin: { accession: `tool-${index}`, snapshot_sha256: 'test-digest',
        execution_status: 'definition_only', blockers: ['No verified execution binding'] } }) });
  });
  await editorHost.open();
  await page.locator('nav.left-rail').getByRole('button', { name: /^Nodes/ }).click();
  await page.getByRole('button', { name: 'Browse more' }).click();
  await page.getByRole('menuitem', { name: /^bio\.tools registry/ }).click();
});

test('paginates all registry definitions and adds a non-executable canvas node', async ({ page }) => {
  const panel = page.locator('.biotools-registry-panel');
  await expect(panel.getByRole('status')).toContainText('85 registry records');
  await expect(panel.getByRole('article')).toHaveCount(40);
  await panel.getByRole('button', { name: 'Next' }).click();
  await expect(panel.getByRole('article').first()).toContainText('Tool 40');
  await panel.getByRole('button', { name: 'Next' }).click();
  await expect(panel.getByRole('article')).toHaveCount(5);
  await panel.getByRole('searchbox').fill('tool-84');
  await expect(panel.getByRole('article')).toHaveCount(1);
  await panel.getByRole('button', { name: 'Add reference node' }).click();
  await expect(page.locator('.bio-node[data-node-id^="biotools_84_"]')).toBeVisible();
  await expect(page.locator('.bio-node[data-node-id^="biotools_84_"]')).toContainText('Reference only');
  await page.waitForTimeout(1200);
  await page.reload({ waitUntil: 'domcontentloaded' });
  await expect(page.locator('.bio-node[data-node-id^="biotools_84_"]')).toBeVisible();
  await expect(page.locator('.bio-node[data-node-id^="biotools_84_"]')).toContainText('Reference only');
});

test('shows search failure and can retry', async ({ page }) => {
  const panel = page.locator('.biotools-registry-panel');
  await page.route('**/api/registry/nodes?**', async route => {
    await route.fulfill({ status: 503, contentType: 'application/json', body: '{"detail":"unavailable"}' });
  });
  await panel.getByRole('searchbox').fill('failure');
  await expect(panel.getByRole('status')).toContainText('unavailable');
  await expect(panel.getByRole('button', { name: 'Retry' })).toBeVisible();
});

test('keeps a failed definition fetch off the canvas', async ({ page }) => {
  const panel = page.locator('.biotools-registry-panel');
  await page.route('**/api/object_info/biotools_84', async route => {
    await route.fulfill({ status: 503, contentType: 'application/json', body: '{"detail":"unavailable"}' });
  });
  await panel.getByRole('searchbox').fill('tool-84');
  await expect(panel.getByRole('article')).toHaveCount(1);
  await panel.getByRole('button', { name: 'Add reference node' }).click();
  await expect(panel.getByRole('alert')).toContainText('Could not add registry node');
  await expect(page.locator('.bio-node[data-node-id^="biotools_84_"]')).toHaveCount(0);
});

test('restores nested imported references and retries failed metadata visibly', async ({ page }) => {
  test.setTimeout(45_000);
  const nodeId = `biotools_${'a'.repeat(32)}`;
  let calls = 0;
  let available = false;
  await page.route(`**/api/object_info/${nodeId}`, async route => {
    calls += 1;
    if (!available) {
      await route.fulfill({ status: 503, contentType: 'application/json', body: '{"detail":"temporary outage"}' });
      return;
    }
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({
      name: nodeId, display_name: 'Recovered reference', category: 'bio.tools',
      input: { required: {}, optional: {} }, output: [], output_name: [],
      registry_origin: { accession: 'recovered', execution_status: 'definition_only', blockers: ['No binding'] },
    }) });
  });
  await page.evaluate(id => localStorage.setItem('bionodulo.local.workflows', JSON.stringify({
    version: 1, activeIndex: 0, workflows: [{ id: 'imported', name: 'Nested import', version: '2.0',
      app: 'bionodulo', nodes: [{ id: 'host', type: 'subgraph', position: [0, 0],
        params: { workflow: { nodes: [{ id: 'ref', type: id, position: [100, 0], params: {} }], edges: [] },
          input_ports: [], output_ports: [] } }], edges: [], groups: [], outputs: {} }],
  })), nodeId);
  await page.reload({ waitUntil: 'domcontentloaded' });
  // A double-click on the title renames a node; one beside it enters a subgraph.
  await page.locator('.bio-node[data-node-id="host"] .bio-node-subgraph-chip').dblclick();
  const nested = page.locator('.bio-node[data-node-id="host.ref"]');
  await expect(nested).toContainText('Reference only');
  await nested.click();
  const runButton = page.locator('.bio-node-toolbar button[aria-label="Execution unavailable for this generated definition"]');
  await expect(runButton).toBeDisabled();
  await expect(page.getByText('Could not load bio.tools node details')).toBeVisible();
  await expect.poll(() => calls, { timeout: 15_000 }).toBe(3);
  available = true;
  await page.locator('.island-pill').click();
  await page.getByRole('button', { name: 'Retry' }).click();
  await expect(nested).toContainText('Recovered reference');
  await expect(nested).toContainText('Reference only');
  await expect(nested).toBeVisible();
  await nested.click();
  await expect(runButton).toBeDisabled();
});
