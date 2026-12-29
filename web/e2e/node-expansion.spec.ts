import { readFileSync, readdirSync } from 'node:fs';
import { resolve } from 'node:path';
import en from '../src/i18n/locales/en';
import { findNodeCategory } from '../src/utils/nodeCategories';
import { paramLabel } from '../src/utils/paramLabels';
import { catalog as info, expect, test } from './fixtures';
import { libraryResult } from './libraryResult';

// Exercise actual shipped metadata, not simplified hand-written demo nodes.
// Host APIs are stubbed: these tests prove editor presentation, not execution.
const nodeRoot = resolve(process.cwd(), '../bionodulo/nodes');
const index: Record<string, string> = JSON.parse(readFileSync(resolve(nodeRoot, 'node_index.json'), 'utf8'));
// Each generator's manifest records the node ids it produced.
const manifestRoot = resolve(process.cwd(), '../reports/node-expansion');
const generated = readdirSync(manifestRoot)
  .filter(name => name.endsWith('-generated.json'))
  .flatMap(name => JSON.parse(readFileSync(resolve(manifestRoot, name), 'utf8')).generated_node_ids as string[]);
const newFamilies = ['csvtk_family', 'emboss_family', 'htslib_tabix_family', 'seqfu_family', 'unikmer_family', 'vcflib_family'];
const additions = [...new Set([...generated, ...Object.keys(index).filter(id =>
  newFamilies.some(family => index[id].startsWith(`bionodulo.nodes.builtin.${family}.`)),
)])].sort();
const families = [...new Set(additions.map(id => index[id].split('.')[3]))];

/** The category as the inspector names it: the label of a known category, else the raw one. */
function categoryLabel(category: string): string {
  const key = findNodeCategory(category)?.labelKey;
  const label = key?.split('.').reduce<unknown>((at, part) => (at as Record<string, unknown> | undefined)?.[part], en);
  return typeof label === 'string' ? label : category;
}

// Allow a cold Vite start before the census begins on Windows test hosts.
test.describe.configure({ timeout: 120_000 });

test.beforeEach(async ({ editorHost, page }) => {
  await editorHost.open();
  await page.locator('nav.left-rail').getByRole('button', { name: /^Nodes/ }).click();
});

for (const family of families) {
  test(`${family}: every added node is searchable, inserts, and exposes its metadata`, async ({ page }) => {
    const errors: string[] = [];
    page.on('pageerror', error => errors.push(error.message));
    const ids = additions.filter(id => index[id].split('.')[3] === family);
    // The family census grows; allow bounded time per editor interaction cycle.
    test.setTimeout(120_000 + ids.length * 5_000);
    for (const id of ids) {
      await test.step(id, async () => {
        await page.locator('.node-search-input').fill(id);
        const result = await libraryResult(page, id);
        await expect(result.locator('.node-search-result-title')).toContainText(info[id].display_name);
        await result.click();
        const node = page.locator(`.bio-node[data-node-id^="${id}_"]`);
        await expect(node.locator('.bio-node-title')).toHaveText(info[id].display_name);
        await expect(node).not.toContainText('[object Object]');
        // Node info opens the inspector on its Info tab; the Parameters tab lists every parameter.
        await node.locator('.bio-node-header').click({ button: 'right' });
        await page.getByRole('menuitem', { name: 'Node info', exact: true }).click();
        const inspector = page.locator('aside.inspector');
        await expect(inspector.getByRole('tab', { name: 'Info' })).toHaveAttribute('aria-selected', 'true');
        expect(info[id].description.trim(), `${id} needs a useful description`).not.toBe('');
        await expect(inspector.locator('.inspector-facts')).toContainText(id);
        await expect(inspector.locator('.inspector-facts')).toContainText(categoryLabel(info[id].category));
        await expect(inspector.locator('.inspector-description')).toHaveText(info[id].description);
        await expect(inspector).not.toContainText('[object Object]');
        if (id === ids[0] || id === 'emboss_water' || id === 'seqkit_pair') {
          await page.screenshot({ path: `test-results/expanded-node-${id}.png`, animations: 'disabled' });
        }
        // A required parameter is a row of the Parameters tab with its label; a required port is in the Info tab's inputs.
        const fields = Object.entries(info[id].input?.required || {});
        for (const [key, spec] of fields) {
          const options = Array.isArray(spec) ? spec[1] as { label?: string } | undefined : undefined;
          await inspector.getByRole('tab', { name: 'Parameters' }).click();
          const row = inspector.locator(`.inspector-param[data-param="${key}"]`);
          if (await row.count()) {
            await expect(row).toContainText(paramLabel(key, options));
          } else {
            await inspector.getByRole('tab', { name: 'Info' }).click();
            await expect(inspector.locator('.inspector-table').first()).toContainText(paramLabel(key, options));
          }
        }
        await inspector.getByRole('button', { name: 'Close the inspector' }).click();
        await expect(inspector).toHaveCount(0);
        if (id === ids[0] || id === 'emboss_water' || id === 'seqkit_pair') {
          await node.screenshot({ path: `test-results/expanded-canvas-${id}.png`, animations: 'disabled' });
        }
        await node.locator('.bio-node-header').click({ button: 'right' });
        // The row shows the Delete command's key beside its title.
        await page.getByRole('menuitem', { name: /^Delete/ }).click();
        await expect(node).toHaveCount(0);
      });
    }
    expect(errors).toEqual([]);
  });
}
