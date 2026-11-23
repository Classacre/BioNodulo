import { readFileSync, readdirSync } from 'node:fs';
import { resolve } from 'node:path';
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
        await node.locator('.bio-node-header').click({ button: 'right' });
        await page.getByRole('menuitem', { name: 'Node info', exact: true }).click();
        const dialog = page.locator('.bio-props-dialog');
        expect(info[id].description.trim(), `${id} needs a useful description`).not.toBe('');
        await expect(dialog.locator('.bio-props-meta')).toContainText(id);
        await expect(dialog.locator('.bio-props-meta')).toContainText(info[id].category);
        await expect(dialog.locator('.bio-props-desc').first()).toHaveText(info[id].description);
        await expect(dialog).not.toContainText('[object Object]');
        // A parameter is listed by its label, a port by its name.
        for (const [key, spec] of Object.entries(info[id].input?.required || {})) {
          const options = Array.isArray(spec) ? spec[1] as { label?: string } | undefined : undefined;
          const escape = (text: string) => text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
          await expect(dialog).toContainText(new RegExp(`${escape(key)}|${escape(paramLabel(key, options))}`));
        }
        if (id === ids[0] || id === 'emboss_water' || id === 'seqkit_pair') {
          await page.screenshot({ path: `test-results/expanded-node-${id}.png`, animations: 'disabled' });
        }
        await dialog.getByRole('button', { name: 'Done', exact: true }).click();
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
