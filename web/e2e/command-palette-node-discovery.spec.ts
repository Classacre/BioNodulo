import { expect, test } from './fixtures';

function fillerNode(index: number) {
  return {
    name: `filler_${index}`,
    display_name: `Filler ${index}`,
    category: 'utility',
    description: 'Filler node for command-palette registry ordering.',
    search_aliases: [`filler-${index}`],
    input: {},
    output: ['STRING'],
    output_name: ['value'],
  };
}

const objectInfoWithLateNode = Object.fromEntries([
  ...Array.from({ length: 40 }, (_, index) => [`filler_${index}`, fillerNode(index)]),
  [
    'llm_prompt',
    {
      name: 'llm_prompt',
      display_name: 'LLM Prompt',
      category: 'ai',
      description: 'Run a prompt against a configured LLM provider.',
      search_aliases: ['ai prompt', 'language model'],
      input: {
        required: {
          prompt: { type: 'STRING' },
        },
      },
      output: ['STRING'],
      output_name: ['response'],
    },
  ],
]);

test('command palette can add nodes beyond the first 40 object_info entries', async ({ editorHost, page }) => {
  editorHost.api({ '/object_info': objectInfoWithLateNode });
  await editorHost.open();
  await expect(page.getByRole('button', { name: /Run workflow/ })).toBeVisible();

  await page.keyboard.press('Control+K');
  await expect(page.getByRole('dialog', { name: 'Command palette' })).toBeVisible();

  await page.getByRole('textbox', { name: 'Search commands' }).fill('language model');
  await expect(page.getByRole('option', { name: /Add LLM Prompt/ })).toBeVisible();

  await page.getByRole('option', { name: /Add LLM Prompt/ }).click();
  // The dynamic island replaced the stats overlay: open the pill (its button
  // is the only .island-pill) and assert the counts + category chip inside.
  // (#bn-boot also carries role="status", so role locators stay ambiguous.)
  await page.locator('.island-pill').click();
  await expect(page.locator('.island-full')).toContainText('1');
  await expect(page.locator('.workflow-stats-cat', { hasText: 'ai' })).toBeVisible();
});
