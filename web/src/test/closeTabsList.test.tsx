// The question asked before several tabs close names each workflow on a line
// of its own, so a name that holds a comma reads as one name, and says what is
// wrong with each line when that differs between them.
import { render } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { askBeforeClosing, type CloseAnswer, type UnsavedTab } from '../features/workflow/closeTabs';
import type { TabSaveState } from '../features/workflow/saveState';
import i18n, { setLanguage } from '../i18n';
import { getDialogSnapshot, resolveDialog, type DialogRequest } from '../state/dialogs';

const t = i18n.t.bind(i18n);

/** Asks about these tabs and hands back the question as shown, still open. */
async function ask(tabs: UnsavedTab[], copies: boolean): Promise<{ question: DialogRequest; answer: Promise<CloseAnswer | null> }> {
  const answer = askBeforeClosing(tabs, t, copies);
  await Promise.resolve();
  const question = getDialogSnapshot().at(-1)!;
  return { question, answer };
}

function shown(question: DialogRequest) {
  const view = render(<div>{question.message}</div>);
  const items = [...view.container.querySelectorAll('li')].map(item => item.textContent);
  const intro = view.container.querySelector('p')?.textContent;
  view.unmount();
  return { items, intro };
}

const tabs = (count: number, state: TabSaveState = 'error'): UnsavedTab[] =>
  Array.from({ length: count }, (_, index) => ({ name: `Doc ${index + 1}`, state, unkept: true }));

const walked: UnsavedTab[] = [
  { name: 'Doc B, not stored', state: 'error', unkept: true },
  { name: 'Doc C', state: 'error', unkept: true },
  { name: 'Doc A, edited in the second page (my copy)', state: 'saved', unkept: true },
];

beforeEach(async () => { await setLanguage('en'); });

afterEach(() => {
  for (const request of getDialogSnapshot()) resolveDialog(request.id, null);
});

describe('closing several tabs that need a question', () => {
  it('lists the names one per line, a name with commas whole on its line, each with its state when they differ', async () => {
    const { question } = await ask(walked, true);
    expect(question.title).toBe('Close 3 workflows?');
    const { items, intro } = shown(question);
    expect(intro).toBe('This browser cannot keep these once they are closed (its storage is full or not available):');
    expect(items).toEqual([
      'Doc B, not stored · not saved on this computer',
      'Doc C · not saved on this computer',
      'Doc A, edited in the second page (my copy) · cannot be kept once closed',
    ]);
    expect(items[0]!.startsWith('Doc B, not stored')).toBe(true);
    expect(items[0]).not.toContain('Doc C');
  });

  it('gives only the names when every tab has the same state: the intro says it', async () => {
    const { question } = await ask(tabs(3), true);
    const { items, intro } = shown(question);
    expect(intro).toBe('These workflows could not be saved on this computer:');
    expect(items).toEqual(['Doc 1', 'Doc 2', 'Doc 3']);
  });

  it('shows at most eight lines, the last one counting the rest', async () => {
    const many = await ask(tabs(12), true);
    expect(shown(many.question).items).toEqual(['Doc 1', 'Doc 2', 'Doc 3', 'Doc 4', 'Doc 5', 'Doc 6', 'Doc 7', 'and 5 more']);
    resolveDialog(many.question.id, null);
    const eight = await ask(tabs(8), true);
    expect(shown(eight.question).items).toEqual(['Doc 1', 'Doc 2', 'Doc 3', 'Doc 4', 'Doc 5', 'Doc 6', 'Doc 7', 'Doc 8']);
  });

  it('judges the states over every tab asked about, also those behind "and N more"', async () => {
    const twelve = [...tabs(11), { name: 'Doc 12', state: 'saved' as const, unkept: true }];
    const { question } = await ask(twelve, true);
    const { items } = shown(question);
    expect(items).toHaveLength(8);
    expect(items[0]).toBe('Doc 1 · not saved on this computer');
    expect(items[7]).toBe('and 5 more');
  });

  it('is a list for every question about several tabs: cloud saves and work kept only in this browser', async () => {
    const cloud = await ask([
      { name: 'Alpha', state: 'error', unkept: false },
      { name: 'Beta', state: 'conflict', unkept: false },
      { name: 'Gamma', state: 'gone', unkept: false },
    ], false);
    expect(shown(cloud.question)).toEqual({
      intro: 'Their changes are not saved to the cloud:',
      items: ['Alpha · not saved to the cloud', 'Beta · someone else saved a newer version', 'Gamma · deleted from the cloud'],
    });
    resolveDialog(cloud.question.id, null);

    const signedOut = await ask(tabs(2, 'signedOut'), false);
    expect(signedOut.question.kind).toBe('confirm');
    expect(shown(signedOut.question)).toEqual({
      intro: 'They are kept only in this browser until you sign in. Closing them discards them:',
      items: ['Doc 1', 'Doc 2'],
    });
  });

  it('says it in Spanish too', async () => {
    await setLanguage('es');
    const walk = await ask(walked, true);
    const { items, intro } = shown(walk.question);
    expect(intro).toBe('Este navegador no puede conservar estos una vez cerrados (su almacenamiento está lleno o no está disponible):');
    expect(items).toEqual([
      'Doc B, not stored · sin guardar en este equipo',
      'Doc C · sin guardar en este equipo',
      'Doc A, edited in the second page (my copy) · no se puede conservar una vez cerrado',
    ]);
    resolveDialog(walk.question.id, null);
    const many = await ask(tabs(12), true);
    expect(shown(many.question).items.at(-1)).toBe('y 5 más');
  });

  it('keeps the sentence for one tab, and the buttons and their order', async () => {
    const one = await ask([{ name: 'Doc A', state: 'saved', unkept: true }], true);
    expect(one.question.message).toBe(
      'This browser cannot keep it once it is closed (its storage is full or not available), so it could not be reopened.',
    );
    resolveDialog(one.question.id, null);
    const several = await ask(walked, true);
    expect(several.question.choices!.map(choice => choice.label)).toEqual(['Close anyway', 'Cancel', 'Save a copy']);
    expect(several.question.choices!.find(choice => choice.primary)?.value).toBe('save');
    resolveDialog(several.question.id, 'save');
    await expect(several.answer).resolves.toBe('save');
  });
});
