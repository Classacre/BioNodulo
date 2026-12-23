import type { Page, Request } from '@playwright/test';
import { catalog, expect, test, type EditorHost } from '../fixtures';
import { openedNodeIds } from '../templateNodeIds';

const nodes = [
  { id: 'str', type: 'string_primitive', position: [0, 0], params: { value: 'hello' } },
  { id: 'dbg', type: 'debug', position: [320, 0], params: {} },
];
const workflow = {
  version: '2.0', app: 'bionodulo', name: 'Long run', description: '', groups: [], nodes,
  edges: [{ id: 'e1', from: { node: 'str', output: 'value' }, to: { node: 'dbg', input: 'value' } }],
};

async function openWorkflow(editorHost: EditorHost, page: Page): Promise<Record<string, string>> {
  editorHost.api({
    '/object_info': Object.fromEntries(['string_primitive', 'debug'].map(id => [id, catalog[id]])),
    '/workflow_templates': { templates: [{
      id: 'long', name: 'Long run', filename: 'long.json', description: '', category: 'Testing', tags: [], tools: [], node_count: nodes.length,
    }] },
    '/workflow_templates/long.json': workflow,
    '/manager/resolve': {
      missing_nodes: [], missing_executables: [], missing_packages: [], missing_r_packages: [], required_packages: [],
      env_id: 'env', env_ready: true, execution_ready: true, installable: true, errors: [], has_issues: false, summary: 'Ready.',
    },
  });
  await editorHost.open('/?template=long');
  await expect(page.locator('.react-flow__node')).toHaveCount(nodes.length);
  return openedNodeIds(page, nodes);
}

const runButton = (page: Page) => page.locator('button.run-split-main');
const status = (page: Page, id: string) => page.locator(`.react-flow__node[data-id="${id}"] .bio-node`);

test('a page loaded again during a run has the Stop button, the state of every node and the queue back', async ({ editorHost, page }) => {
  let submitted = '';
  const ids = await openWorkflow(editorHost, page);
  editorHost.api({
    '/runs': (request: Request) => {
      if (request.method() !== 'POST') return {};
      submitted = (request.postDataJSON() as { workflow: { id: string } }).workflow.id;
      return { run_id: 'r-long', status: 'queued', workflow_name: 'Long run' };
    },
  });
  await runButton(page).click();
  await expect(runButton(page)).toHaveText(/Stop/);

  const entry = { workflow_id: submitted, workflow_name: 'Long run', execution_plan: [ids.str, ids.dbg] };
  editorHost.api({
    '/queue': {
      running: [{ ...entry, run_id: 'r-long', status: 'running', node_statuses: [{ node_id: ids.str, status: 'completed' }, { node_id: ids.dbg, status: 'running' }] }],
      pending: [{ ...entry, run_id: 'r-other', status: 'pending', node_statuses: [] }],
    },
  });
  await page.reload({ waitUntil: 'domcontentloaded' });
  await expect(runButton(page)).toHaveAccessibleName(/^Running 2 of 2/);
  await expect(status(page, ids.str)).toHaveAttribute('data-status', 'completed');
  await expect(status(page, ids.dbg)).toHaveAttribute('data-status', 'running');
  await expect(page.locator('.topbar .runs-button .runs-button-badge')).toHaveAttribute('data-count', '2');
});

test('what only the engine finds is listed in Issues and marked on its node before Run is pressed', async ({ editorHost, page }) => {
  editorHost.api({
    '/workflow/validate': (request: Request) => {
      const { workflow: sent } = request.postDataJSON() as { workflow: { nodes: Array<{ id: string; type: string }> } };
      const id = sent.nodes.find(node => node.type === 'debug')!.id;
      const message = `Node '${id}' (debug) references unknown workflow parameter 'depth' in params.label`;
      return { valid: false, errors: [message], warnings: [], node_errors: { [id]: [{ code: 'invalid_parameter', message }] }, graph_errors: [] };
    },
  });
  const ids = await openWorkflow(editorHost, page);
  await expect(page.locator(`.react-flow__node[data-id="${ids.dbg}"] .bio-node-issue-mark`)).toBeVisible();
  await page.locator('nav.left-rail').getByRole('button', { name: /^Issues/ }).click();
  await expect(page.locator('.issues-panel .issue-row')).toHaveText(/Debug references unknown workflow parameter 'depth'/);
  await expect(page.locator('.run-blocked-mark')).toHaveText('1');
});
