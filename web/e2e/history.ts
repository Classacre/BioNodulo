import { expect, type FrameLocator, type Page } from '@playwright/test';

const line = (page: Page | FrameLocator) => page.getByRole('menuitem', { name: /^Histor(y|ial)/ });

/** Opens or closes the History panel as a person does: the last line of the menu beside Run. */
export async function toggleHistory(page: Page | FrameLocator): Promise<void> {
  await page.locator('.topbar .run-split-toggle').click();
  await line(page).click();
}

/** What the menu beside Run calls the panel, with how many runs are active. Leaves the menu closed. */
export async function expectHistoryLine(page: Page, name: string): Promise<void> {
  await page.locator('.topbar .run-split-toggle').click();
  await expect(line(page)).toHaveAccessibleName(name);
  await page.keyboard.press('Escape');
  await expect(line(page)).toHaveCount(0);
}
