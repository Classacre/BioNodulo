import { describe, expect, it } from 'vitest';
import rawMetadata from '../../../bionodulo/nodes/node_metadata.json';
import i18n, { loadLanguage } from '../i18n';
import { nodeColor } from '../utils/nodeColor';
import type { NodeMetadata } from '../types';
import {
  DEFAULT_OPEN_NODE_CATEGORIES, NODE_CATEGORIES, canonicalNodeCategory, compareNodeCategories,
  findNodeCategory, nodeCategoryDisplayLabel,
} from '../utils/nodeCategories';

// The shipped catalogue is what the backend serves as /object_info, so its
// categories are exactly the ids the table has to know.
const catalog = rawMetadata as unknown as Record<string, Pick<NodeMetadata, 'id' | 'category' | 'display_name'>>;
const emitted = [...new Set(Object.values(catalog).map(meta => meta.category))].sort();

describe('node category table', () => {
  it('knows every category the backend emits', () => {
    expect(emitted.length).toBeGreaterThan(20);
    expect(emitted.filter(category => !findNodeCategory(category))).toEqual([]);
  });

  it('gives every category a translated label, an order and a colour in each language', async () => {
    await loadLanguage('es');
    for (const language of ['en', 'es']) {
      const t = i18n.getFixedT(language);
      for (const category of emitted) {
        const row = findNodeCategory(category)!;
        const label = nodeCategoryDisplayLabel(category, t, 'Other');
        expect(i18n.exists(row.labelKey, { lng: language }), `${language} ${row.labelKey}`).toBe(true);
        expect(label, `${language} ${category}`).not.toBe(row.labelKey);
        expect(label.trim()).not.toBe('');
        expect(Number.isInteger(row.order)).toBe(true);
        expect(row.color).toMatch(/^#[0-9a-f]{6}$/);
      }
    }
  });

  it('colours each node from its category row', () => {
    for (const meta of Object.values(catalog)) {
      expect(nodeColor(meta as NodeMetadata), meta.id).toBe(findNodeCategory(meta.category)!.color);
    }
  });

  it('has one row per id and a distinct order per row', () => {
    expect(new Set(NODE_CATEGORIES.map(row => row.id)).size).toBe(NODE_CATEGORIES.length);
    expect(new Set(NODE_CATEGORIES.map(row => row.order)).size).toBe(NODE_CATEGORIES.length);
  });

  it('treats older spellings as the same category', () => {
    expect(canonicalNodeCategory('Quality Control')).toBe('qc');
    expect(canonicalNodeCategory('RNA-Seq')).toBe('rna_seq');
    expect(canonicalNodeCategory('Utility')).toBe('utils');
    expect(canonicalNodeCategory('Single Cell')).toBe('single_cell');
    const t = i18n.getFixedT('en');
    expect(nodeCategoryDisplayLabel('Quality Control', t, 'Other')).toBe(nodeCategoryDisplayLabel('qc', t, 'Other'));
  });

  it('shows an unknown category as it is, after the known ones, and Other last', () => {
    const t = i18n.getFixedT('en');
    expect(canonicalNodeCategory('bio.tools')).toBe('bio.tools');
    expect(canonicalNodeCategory(undefined)).toBe('Other');
    expect(canonicalNodeCategory('')).toBe('Other');
    expect(nodeCategoryDisplayLabel('bio.tools', t, 'Other')).toBe('bio.tools');
    expect(nodeCategoryDisplayLabel(undefined, t, 'Misc')).toBe('Misc');
    expect(['Other', 'bio.tools', 'utils', 'input'].sort(compareNodeCategories)).toEqual(['input', 'utils', 'bio.tools', 'Other']);
  });

  it('falls back to keyword colours for a category outside the table', () => {
    expect(findNodeCategory('Custom')).toBeUndefined();
    expect(nodeColor({ id: 'my_trimmer', display_name: 'My trimmer', category: 'Custom' } as NodeMetadata))
      .toBe(findNodeCategory('trimming')!.color);
  });

  it('opens input and quality control by default', () => {
    expect([...DEFAULT_OPEN_NODE_CATEGORIES].sort()).toEqual(['input', 'qc']);
  });
});
