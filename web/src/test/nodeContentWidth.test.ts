import { describe, expect, it } from 'vitest';
import rawMetadata from '../../../bionodulo/nodes/node_metadata.json';
import { normalizeObjectInfo } from '../hooks/data/useObjectInfo';
import { contentNodeWidth, NODE_MAX_AUTO_WIDTH } from '../components/canvas/portLabels';
import { createNodeFromMeta } from '../features/canvasInput/createNode';
import { newNodeSize } from '../features/canvasInput/placement';
import type { NodeMetadata, WorkflowNode } from '../types';
import { NODE_WIDTH } from '../utils/nodeLayout';
import { estimateNodeHeight } from '../utils/workflowThumbnail';

const catalogue = normalizeObjectInfo(rawMetadata);
// 6.8 px a character: the average of the node font at 12 px.
const measure = (text: string) => text.length * 6.8;

describe('the width a node is added at', () => {
  it('keeps the default width for a node whose labels fit it', () => {
    expect(contentNodeWidth(catalogue.string_primitive, {}, measure)).toBe(NODE_WIDTH);
    expect(contentNodeWidth(catalogue.debug, {}, measure)).toBe(NODE_WIDTH);
  });

  it('widens a node until its two port columns show their longest labels whole side by side', () => {
    const meta = catalogue.adapter_removal;
    const width = contentNodeWidth(meta, {}, measure);
    expect(width).toBeGreaterThan(NODE_WIDTH);
    expect(width).toBeLessThanOrEqual(NODE_MAX_AUTO_WIDTH);
    expect(width % 10).toBe(0);
    // The longest input and the longest output label, each column's 22 px, the gap between them and the border.
    const labels = (text: string) => measure(text) + 22;
    expect(width).toBeGreaterThanOrEqual(labels('Reads collection') + labels('Output interleaved truncated') + 8 + 2);
  });

  it('widens a node until the label column shows the labels of the fields it shows, and never past its limit', () => {
    const fastp = contentNodeWidth(catalogue.fastp, {}, measure);
    expect(fastp).toBeGreaterThan(NODE_WIDTH);
    const long: NodeMetadata = {
      id: 'long', display_name: 'Long', category: 'utils', description: '',
      input_types: { required: { [`a_${'very_'.repeat(12)}long_name`]: { type: 'INT', default: 1 } }, optional: {} },
      return_types: [], return_names: [],
    } as unknown as NodeMetadata;
    expect(contentNodeWidth(long, {}, measure)).toBe(NODE_MAX_AUTO_WIDTH);
  });

  it('counts the fields the node shows: more of them with every field shown', () => {
    const meta = catalogue.mmseqs2_taxonomy_assignment;
    expect(contentNodeWidth(meta, {}, measure, 'all')).toBeGreaterThanOrEqual(contentNodeWidth(meta, {}, measure, 'compact'));
  });

  it('is stored on a node made from the catalogue only when it is wider than the default, and placement uses it', () => {
    const wide = createNodeFromMeta(catalogue.adapter_removal);
    expect(wide.ui?.width).toBeGreaterThan(NODE_WIDTH);
    expect(newNodeSize(wide, catalogue.adapter_removal).width).toBe(wide.ui?.width);
    expect(createNodeFromMeta(catalogue.string_primitive).ui).toEqual({ title: catalogue.string_primitive.display_name });
  });
});

describe('the height estimate of a wider node', () => {
  it('wraps a text box in the room the width gives it', () => {
    const meta = {
      id: 'text', display_name: 'Text', category: 'utils', description: '',
      input_types: { required: { body: { type: 'STRING', multiline: true, default: '' } }, optional: {} },
      return_types: ['STRING'], return_names: ['text'],
    } as unknown as NodeMetadata;
    const body = 'word '.repeat(60).trim();
    const node = (width?: number): WorkflowNode => ({
      id: 'n', type: 'text', position: [0, 0], params: { body }, ui: width ? { width } : {},
    });
    expect(estimateNodeHeight(node(340), meta, [])).toBeLessThan(estimateNodeHeight(node(), meta, []));
  });
});
