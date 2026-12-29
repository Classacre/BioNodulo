// What the rows in a workflow's picture must leave alone: the height a node is
// given before it is measured (placement uses it), the recent cards, a picture
// drawn without rows, and the template cards the browser draws. Each is
// compared byte for byte with the renderer from before there were rows.
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import postcss from 'postcss';
import { afterEach, describe, expect, it, vi } from 'vitest';
import rawMetadata from '../../../bionodulo/nodes/node_metadata.json';
import { normalizeObjectInfo } from '../hooks/data/useObjectInfo';
import { BUILT_IN_PALETTES, completePalette } from '../state/palettes';
import { TEMPLATE_CARD_SHOWN_SCALE, getOrRenderTemplateThumbnail } from '../state/templateThumbnails';
import type { Workflow, WorkflowEdge, WorkflowNode } from '../types';
import { NODE_TEXT_LINE_H, takesLines } from '../utils/nodeLayout';
import { resolveNodeOutputs } from '../utils/nodeOutputs';
import { workflowPicture } from '../utils/workflowPicture';
import { estimateNodeHeight, renderRecentThumbnail, renderWorkflowThumbnail, type ThumbnailTheme } from '../utils/workflowThumbnail';
import * as before from './helpers/workflowThumbnailBeforeCp111';

const catalogue = normalizeObjectInfo(rawMetadata);

/**
 * The workflow with each list in a field for several values as one text. Such
 * a list has stood one value on each line since, so its node is taller now
 * (the last test here); everything else is compared as it is shipped.
 */
function listsAsText(workflow: Workflow): Workflow {
  const asText = ({ type, params }: WorkflowNode) => Object.fromEntries(Object.entries(params ?? {}).map(([key, value]) => {
    const spec = catalogue[type]?.input_types?.required?.[key] ?? catalogue[type]?.input_types?.optional?.[key];
    return [key, spec && takesLines(spec) && Array.isArray(value) ? value.join(', ') : value];
  }));
  return { ...workflow, nodes: workflow.nodes.map(node => ({ ...node, params: asText(node) })) };
}

const shipped = Object.entries(import.meta.glob<Workflow>('../../../templates/*.json', { eager: true, import: 'default' }))
  .map(([path, workflow]) => [path.split('/').at(-1)!.replace(/\.json$/, ''), workflow] as const);
const templates = shipped.map(([id, workflow]) => [id, listsAsText(workflow)] as const);

/** `count` nodes of the catalogue in a grid, 300 x 360 px apart, linked in a chain. */
function grid(count: number): Workflow {
  const types = Object.keys(catalogue).filter(id => !['group', 'note', 'reroute', 'subgraph'].includes(id)).slice(0, 400);
  const columns = Math.ceil(Math.sqrt(count * 1.6));
  const nodes: WorkflowNode[] = Array.from({ length: count }, (_, i) => ({
    id: `n${i}`, type: types[(i * 37) % types.length], position: [(i % columns) * 300, Math.floor(i / columns) * 360], params: {},
  }));
  const edges = nodes.slice(1).flatMap<WorkflowEdge>((node, i) => {
    const [output] = resolveNodeOutputs(catalogue[nodes[i].type], {});
    return output ? [{ id: `e${i}`, from: { node: nodes[i].id, output: output.name }, to: { node: node.id, input: 'x' } }] : [];
  });
  return { id: `grid${count}`, version: '2.0', app: 'bionodulo', name: `grid${count}`, nodes, edges } as unknown as Workflow;
}

const workflows = [...templates, ...[1, 5, 30, 200].map(count => [`${count} nodes`, grid(count)] as const)];

const themeOf = (id: string): ThumbnailTheme => {
  const raw = BUILT_IN_PALETTES.find(palette => palette.id === id)!;
  const tokens = completePalette(raw)[raw.mode ?? 'light'];
  return { canvas: tokens.canvas, surface: tokens.surface, text: tokens.text, muted: id === 'dark' ? '#94a3b8' : '#64748b', border: tokens.border };
};

describe('what the rows of a picture leave as it was', () => {
  it('compares every shipped template', () => {
    expect(templates.length).toBeGreaterThanOrEqual(23);
  });

  it('gives every node of the templates and every type of the catalogue the same height', () => {
    for (const [name, workflow] of templates) {
      for (const node of workflow.nodes) {
        const linked = workflow.edges.filter(edge => edge.to.node === node.id).map(edge => edge.to.input);
        const meta = catalogue[node.type] ?? node.node_info ?? null;
        expect(estimateNodeHeight(node, meta, linked), `${name}: ${node.id}`).toBe(before.estimateNodeHeight(node, meta, linked));
      }
    }
    for (const [type, meta] of Object.entries(catalogue)) {
      const node: WorkflowNode = { id: 'n', type, position: [0, 0], params: {} };
      expect(estimateNodeHeight(node, meta, []), type).toBe(before.estimateNodeHeight(node, meta, []));
    }
  });

  it('is taller only where a shipped template holds a list of several values: by a line for each further one', () => {
    const taller = shipped.flatMap(([name, workflow]) => workflow.nodes.flatMap(node => {
      const linked = workflow.edges.filter(edge => edge.to.node === node.id).map(edge => edge.to.input);
      const meta = catalogue[node.type] ?? node.node_info ?? null;
      const more = estimateNodeHeight(node, meta, linked) - before.estimateNodeHeight(node, meta, linked);
      return more ? [[name, node.type, more]] : [];
    }));
    // Two read files of one Input FASTQ, and one tool with a list of numbers.
    const pairs = ['assembly_pipeline', 'chip_seq_pipeline', 'crispr_editing_pipeline', 'differential_expression', 'fastq_qc_pipeline',
      'metagenomics_pipeline', 'rna_seq_pipeline', 'variant_calling_pipeline', 'wgs_variant_pipeline'];
    expect(new Set(taller.map(([, type, more]) => `${type} ${more}`))).toEqual(
      new Set([`input_fastq ${NODE_TEXT_LINE_H}`, `xcms_retention_correction ${NODE_TEXT_LINE_H}`]));
    expect([...new Set(taller.map(([name]) => name))].sort()).toEqual([...pairs, 'metabolomics_lcms_pipeline'].sort());
  });

  it.each(workflows)('draws the same recent card of %s, with and without the catalogue', (_, workflow) => {
    const card = renderRecentThumbnail(workflow, catalogue);
    expect(card).toMatch(/^data:image\/svg/);
    expect(card === before.renderRecentThumbnail(workflow, catalogue)).toBe(true);
    expect(renderRecentThumbnail(workflow) === before.renderRecentThumbnail(workflow)).toBe(true);
  });

  it.each(workflows)('draws the same picture of %s when no rows are asked for', (_, workflow) => {
    for (const theme of [themeOf('light'), themeOf('dark')]) {
      const options = { width: 640, height: 400, objectInfo: catalogue, theme };
      expect(renderWorkflowThumbnail(workflow, options) === before.renderWorkflowThumbnail(workflow, options)).toBe(true);
    }
  });
});

describe('the template cards the browser draws', () => {
  afterEach(() => { vi.unstubAllGlobals(); });

  it.each(templates)('are the same picture of %s as before', async (id, workflow) => {
    // The picture handed to the PNG encoder; the encoder itself needs a browser.
    const drawn: string[] = [];
    vi.stubGlobal('Image', class {
      onerror: (() => void) | null = null;
      set src(url: string) {
        drawn.push(url);
        queueMicrotask(() => this.onerror?.());
      }
    });
    await getOrRenderTemplateThumbnail(id, workflow, catalogue);
    expect(drawn).toHaveLength(1);
    expect(drawn[0] === before.renderWorkflowThumbnail(workflow, { objectInfo: catalogue })).toBe(true);
  });

  it('are shown no larger than the share they are drawn for', () => {
    const css = postcss.parse(readFileSync(resolve(__dirname, '../styles/panels.css'), 'utf8'));
    const shares: number[] = [];
    css.walkRules(/\.template-thumbnail$/, rule => {
      const size = (prop: string) => {
        const decl = rule.nodes.find(node => node.type === 'decl' && node.prop === prop);
        return decl?.type === 'decl' ? parseFloat(decl.value) : NaN;
      };
      if (!Number.isNaN(size('width'))) shares.push(Math.max(size('width') / 640, size('height') / 400));
    });
    expect(shares.length).toBeGreaterThanOrEqual(2);
    for (const share of shares) expect(share).toBeLessThanOrEqual(TEMPLATE_CARD_SHOWN_SCALE);
  });
});

describe('the size of a picture with rows', () => {
  it.each(workflows)('stays within bounds for %s', (_, workflow) => {
    const plain = renderWorkflowThumbnail(workflow, { objectInfo: catalogue }).length;
    for (const quality of [1, 0.92]) {
      const length = workflowPicture(workflow, { objectInfo: catalogue, quality }).length;
      expect(length / plain, `at Resolution ${quality}`).toBeLessThanOrEqual(2.5);
      expect(length).toBeLessThan(256 * 1024);
    }
  });
});
