import { catalog, expect, test } from './fixtures';

test('workspace drops and clipboard uploads populate the executable Input File field', async ({ editorHost, page }) => {
  let submittedNodes: Array<{ type: string; params: Record<string, unknown> }> = [];
  // Every API request is intercepted: this inspects composition/submission and
  // does not upload user data or execute a workflow.
  editorHost.api({
    '/object_info': { input_file: catalog.input_file },
    '/workspace/root': { root: 'D:\\workspace' },
    '/workspace/files': request => new URL(request.url()).searchParams.get('path') === 'fixtures'
      ? { path: 'fixtures', entries: [{ name: 'counts.tsv', path: 'fixtures\\counts.tsv', type: 'file', size: 40 }] }
      : { path: '.', entries: [{ name: 'fixtures', path: 'fixtures', type: 'directory' }] },
    '/workspace/upload': { path: 'uploads/pasted.tsv', original_name: 'pasted.tsv', content_type: 'text/plain' },
    '/manager/resolve': {
      missing_nodes: [], missing_executables: [], missing_packages: [], missing_r_packages: [],
      required_packages: [], env_id: '', env_ready: false, execution_ready: true,
      installable: false, errors: [], has_issues: false, summary: 'Ready.',
    },
    '/runs': request => {
      if (request.method() !== 'POST') return {};
      submittedNodes = request.postDataJSON().workflow.nodes;
      return { run_id: 'intercepted-preview', status: 'dry_run', execution_order: [] };
    },
  });

  await editorHost.open();
  await page.locator('nav.left-rail').getByRole('button', { name: /^Files/ }).click();
  await page.getByText('fixtures', { exact: true }).dblclick();
  // Dropped beside the start card, which sits in the middle of the canvas the open panel leaves.
  await page.getByText('counts.tsv', { exact: true }).dragTo(page.locator('.react-flow__pane'), { targetPosition: { x: 80, y: 80 } });
  await expect(page.locator('.react-flow__node')).toHaveCount(1);
  await page.evaluate(() => {
    const data = new DataTransfer();
    data.items.add(new File(['gene\tcount\na\t10\n'], 'pasted.tsv', { type: 'text/plain' }));
    document.body.dispatchEvent(new ClipboardEvent('paste', { clipboardData: data, bubbles: true }));
  });
  await expect(page.locator('.react-flow__node')).toHaveCount(2);
  await page.getByRole('button', { name: /^Run workflow/ }).click();
  await expect.poll(() => submittedNodes.length).toBe(2);
  expect(submittedNodes.map(node => node.type)).toEqual(['input_file', 'input_file']);
  expect(submittedNodes.map(node => node.params.file)).toEqual(['fixtures/counts.tsv', 'uploads/pasted.tsv']);
  expect(submittedNodes.every(node => !Object.hasOwn(node.params, 'path'))).toBe(true);
});
