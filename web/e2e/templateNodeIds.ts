import type { Page } from '@playwright/test';

/**
 * The id each node of a template got on the canvas. A template's nodes get
 * fresh ids when it opens (`<type>_<8 hex characters>`, as every added node),
 * in the template's order, and the canvas draws them in that order: a
 * template node is the one of its type at the same place among the nodes of
 * that type. Call it once every node is drawn.
 */
export async function openedNodeIds(page: Page, nodes: ReadonlyArray<{ id: string; type: string }>): Promise<Record<string, string>> {
  const loaded = await page.locator('.react-flow__node[data-id]').evaluateAll(els => els.map(el => el.getAttribute('data-id') ?? ''));
  const seen = new Map<string, number>();
  return Object.fromEntries(nodes.map(node => {
    const place = seen.get(node.type) ?? 0;
    seen.set(node.type, place + 1);
    const ofType = loaded.filter(id => id.length === node.type.length + 9 && id.startsWith(`${node.type}_`) && /^[0-9a-f]{8}$/.test(id.slice(-8)));
    return [node.id, ofType[place] ?? node.id];
  }));
}
