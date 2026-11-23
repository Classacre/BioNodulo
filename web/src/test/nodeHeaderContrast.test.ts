// The title and the icons of a node header take their colour from the header
// colour: every colour the app gives a node, and every colour a shipped
// template gives one, carries a title at 4.5:1 or better. The contrast is
// computed here from the WCAG definition, not with the app's own helper.
import { readFileSync, readdirSync } from 'node:fs';
import { resolve } from 'node:path';
import { createElement } from 'react';
import { render } from '@testing-library/react';
import { ReactFlowProvider } from '@xyflow/react';
import { describe, expect, it } from 'vitest';
import BioNode from '../components/canvas/BioNode';
import SubgraphIONode from '../components/canvas/SubgraphIONode';
import type { GraphNode } from '../components/canvas/canvasModel';
import { DEFAULT_NODE_COLORS } from '../utils/nodeColor';
import { NODE_CATEGORIES } from '../utils/nodeCategories';
import { DARK_TEXT_ON_COLOR, textColorOn } from '../utils/typeColors';

function luminance(hex: string): number {
  const [r, g, b] = [1, 3, 5].map(offset => {
    const c = parseInt(hex.slice(offset, offset + 2), 16) / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function contrast(a: string, b: string): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}

/** The colours the shipped templates store on their nodes (ui.color). */
function templateNodeColors(): string[] {
  const dir = resolve(process.cwd(), '..', 'templates');
  const colors = new Set<string>();
  for (const file of readdirSync(dir).filter(name => name.endsWith('.json'))) {
    const workflow = JSON.parse(readFileSync(resolve(dir, file), 'utf8')) as { nodes?: Array<{ ui?: { color?: string } }> };
    for (const node of workflow.nodes ?? []) if (node.ui?.color) colors.add(node.ui.color.toLowerCase());
  }
  return [...colors];
}

const SHIPPED = [...new Set([...NODE_CATEGORIES.map(category => category.color), ...DEFAULT_NODE_COLORS, ...templateNodeColors()])];

function tool(color: string): GraphNode {
  return {
    id: 'node', type: 'fastp', category: 'trimming', width: 220, height: 0,
    inputs: [], outputs: [], params: {}, linkedParams: [], meta: null, color, muted: false,
    bypassed: false, collapsed: false, pinned: true, shape: 'round', title: 'fastp', visualOnly: false, isSubgraph: false,
  };
}

function header(g: GraphNode): HTMLElement {
  const props = { id: g.id, selected: false, data: { g, categoryLabel: 'Trimming', missingDependency: false } };
  const { container } = render(createElement(ReactFlowProvider, null, createElement(BioNode, props as never)));
  return container.querySelector<HTMLElement>('.bio-node-header')!;
}

describe('node header contrast', () => {
  it('covers the category table, the keyword colours and the colours of the shipped templates', () => {
    expect(SHIPPED.length).toBeGreaterThan(40);
    for (const color of SHIPPED) expect(color).toMatch(/^#[0-9a-f]{6}$/i);
    expect(SHIPPED).toEqual(expect.arrayContaining(['#f59e0b', '#22c55e', '#06b6d4', '#8b5cf6', '#6366f1', '#10b981']));
  });

  it('gives every shipped node colour a title colour at 4.5:1 or better', () => {
    const weak = SHIPPED
      .map(color => ({ color, text: textColorOn(color), ratio: contrast(color, textColorOn(color)) }))
      .filter(({ ratio }) => ratio < 4.5);
    expect(weak).toEqual([]);
  });

  it('is dark on the light amber, green and cyan, and white on slate and the dark colours', () => {
    for (const color of ['#f59e0b', '#22c55e', '#06b6d4', '#14b8a6']) expect(textColorOn(color)).toBe(DARK_TEXT_ON_COLOR);
    for (const color of ['#475569', '#64748b', '#1d4ed8', '#7c3aed', '#b91c1c']) expect(textColorOn(color)).toBe('#ffffff');
  });

  it('colours the header text of every node, not only of a note, and says which it is for the rename field', () => {
    const light = header(tool('#f59e0b'));
    expect(light.style.color).toBe('rgb(2, 6, 23)');
    expect(light.dataset.text).toBe('dark');
    // The pin icon draws in currentColor, so it follows the title.
    expect(light.querySelector('.bio-node-flag svg')?.getAttribute('stroke')).toBe('currentColor');
    const dark = header(tool('#475569'));
    expect(dark.style.color).toBe('rgb(255, 255, 255)');
    expect(dark.dataset.text).toBe('light');
  });

  it('colours the header of the Subgraph Inputs and Outputs panels like the subgraph node on the same indigo', () => {
    for (const kind of ['inputs', 'outputs'] as const) {
      const props = { id: `io-${kind}`, selected: false, data: { kind, ports: [] } };
      const { container } = render(createElement(ReactFlowProvider, null, createElement(SubgraphIONode, props as never)));
      const io = container.querySelector<HTMLElement>('.bio-node-header')!;
      expect(io.style.color).toBe('rgb(2, 6, 23)');
      expect(io.dataset.text).toBe('dark');
      expect(contrast('#6366f1', DARK_TEXT_ON_COLOR)).toBeGreaterThanOrEqual(4.5);
      // The subgraph node drawn through BioNode on that indigo gets the same title colour.
      expect(header({ ...tool('#6366f1'), isSubgraph: true }).style.color).toBe(io.style.color);
    }
  });
});
