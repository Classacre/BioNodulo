// The rows in the picture of a workflow: which are drawn at which size, that
// they are the canvas's rows under the canvas's names, where the links meet
// them, and that a picture shows no value and stays a valid image whatever a
// name holds.
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import rawMetadata from '../../../bionodulo/nodes/node_metadata.json';
import { LOD_ZOOM } from '../components/canvas/ZoomLod';
import i18n, { setLanguage } from '../i18n';
import { normalizeObjectInfo } from '../hooks/data/useObjectInfo';
import { setSetting } from '../settings/store';
import type { NodeMetadata, ObjectInfo, Workflow, WorkflowEdge, WorkflowNode } from '../types';
import { isDrawingOnly } from '../utils/drawingOnly';
import { getVisibleInputSpecs } from '../utils/nodeInputVisibility';
import { NODE_FIELDS_PAD, NODE_HEADER_H, NODE_PIN_H, isInlineFileValueSpec, isInteractiveWidgetSpec } from '../utils/nodeLayout';
import { resolveNodeOutputs } from '../utils/nodeOutputs';
import { paramLabel } from '../utils/paramLabels';
import { partitionParams } from '../utils/paramVisibility';
import { getSubgraphPorts, subgraphPortLabels } from '../utils/subgraphView';
import { ROW_MARKS_SCALE, ROW_NAMES_SCALE, nodeBodyRows, rowTier, workflowPicture } from '../utils/workflowPicture';
import { estimateNodeHeight, renderRecentThumbnail, renderWorkflowThumbnail, type RenderOptions } from '../utils/workflowThumbnail';
import * as before from './helpers/workflowThumbnailBeforeCp111';

const catalogue = normalizeObjectInfo(rawMetadata);
const templates = Object.entries(import.meta.glob<Workflow>('../../../templates/*.json', { eager: true, import: 'default' }))
  .map(([path, workflow]) => [path.split('/').at(-1)!.replace(/\.json$/, ''), workflow] as const);
const robust = templates.find(([id]) => id === 'robust_designer')![1];

const wf = (nodes: WorkflowNode[], edges: WorkflowEdge[] = []) => (
  { id: 'wf', version: '2.0', app: 'bionodulo', name: 'Rows', nodes, edges }) as unknown as Workflow;
const node = (id: string, type: string, x = 0, extra: Partial<WorkflowNode> = {}): WorkflowNode => (
  { id, type, position: [x, 0], params: {}, ...extra });
const edge = (from: string, output: string, to: string, input: string): WorkflowEdge => (
  { id: `${from}-${to}-${input}`, from: { node: from, output }, to: { node: to, input } });

const decode = (url: string) => decodeURIComponent(url.slice(url.indexOf(',') + 1));
function parse(url: string): Document {
  const svg = new DOMParser().parseFromString(decode(url), 'image/svg+xml');
  expect(svg.querySelector('parsererror')?.textContent ?? null).toBeNull();
  return svg;
}
const picture = (workflow: Workflow, options: RenderOptions = {}) =>
  parse(workflowPicture(workflow, { objectInfo: catalogue, ...options }));
const num = (element: Element, name: string) => Number(element.getAttribute(name));
const words = (elements: Iterable<Element>) => [...elements].map(element => element.textContent);

interface Drawn { left: string[]; right: string[]; texts: Element[]; dots: Element[]; bars: Element[]; group: Element; body: Element }
/** The rows drawn on each node, in the order of the nodes. */
function rowsIn(svg: Document): Drawn[] {
  return [...svg.querySelectorAll('g.node-rows')].map(group => {
    const texts = [...group.querySelectorAll('text')];
    return {
      left: words(texts.filter(text => !text.hasAttribute('text-anchor'))) as string[],
      right: words(texts.filter(text => text.getAttribute('text-anchor') === 'end')) as string[],
      texts, dots: [...group.querySelectorAll('circle')], bars: [...group.querySelectorAll('rect')],
      group, body: group.previousElementSibling!.previousElementSibling!,
    };
  });
}

/** Picture pixels per canvas pixel, from a node that is drawn as wide as `width` canvas pixels. */
const scaleOf = (drawn: Drawn, width = 220) => num(drawn.body, 'width') / width;

/** What the canvas writes on a node, by its own rules. */
function canvasRows(item: WorkflowNode, linked: string[], density: 'compact' | 'all' = 'compact') {
  const meta = catalogue[item.type] ?? item.node_info ?? null;
  const params = item.params;
  if (item.type === 'subgraph') {
    const named = (side: 'input_ports' | 'output_ports') =>
      getSubgraphPorts(item, side).map(port => subgraphPortLabels(item, side, catalogue).get(port.name)!);
    return { inputs: named('input_ports'), outputs: named('output_ports'), fields: [] as string[] };
  }
  const visible = getVisibleInputSpecs(meta, params);
  const layers = partitionParams(meta, params, linked, density, item.ui?.shownParams);
  const label = ({ key, spec }: { key: string; spec: { label?: string } }) => paramLabel(key, spec);
  const expanded = item.ui?.paramsExpanded;
  const advancedOpen = layers.more.length === 0 ? expanded !== undefined : expanded === 'all';
  return {
    inputs: Object.entries({ ...visible.required, ...visible.optional })
      .filter(([key, spec]) => !isInteractiveWidgetSpec(spec) || isInlineFileValueSpec(meta, key, spec))
      .map(([key, spec]) => paramLabel(key, spec)),
    outputs: resolveNodeOutputs(meta, params).map(output => paramLabel(output.name)),
    fields: [
      ...layers.shown.map(label),
      ...(layers.more.length ? [i18n.t('canvas.params.more', { count: layers.more.length + layers.advanced.length })] : []),
      ...(expanded ? layers.more.map(label) : []),
      ...(layers.advanced.length && (!layers.more.length || expanded)
        ? [i18n.t('canvas.params.advanced', { count: layers.advanced.length })] : []),
      ...(advancedOpen ? layers.advanced.map(label) : []),
    ],
  };
}

/** Each drawn name is the canvas's, or its start and, after the ellipsis, nothing or its end. */
function expectNames(drawn: string[], whole: string[]) {
  expect(drawn).toHaveLength(whole.length);
  drawn.forEach((name, i) => {
    const [start, end] = name.split('…');
    if (end === undefined) expect(name).toBe(whole[i]);
    else expect(whole[i].startsWith(start) && whole[i].endsWith(end), `"${name}" is "${whole[i]}" cut`).toBe(true);
  });
}

const IMPORT_TWO = wf(
  [node('file', 'input_file', 0, { params: { file: 'design.xml', source: 'url' } }), node('sbol', 'sbol_design_import', 300)],
  [edge('file', 'file', 'sbol', 'sbol_file')],
);

beforeEach(async () => {
  await setLanguage('en');
});
afterEach(() => {
  setSetting('bionodulo.canvas.paramDensity', 'compact');
  setSetting('bionodulo.canvas.nodeFontSize', 12);
});

describe('which rows a picture draws', () => {
  it('names rows from the zoom at which the canvas does', () => {
    expect(ROW_NAMES_SCALE).toBe(LOD_ZOOM);
  });

  it('decides by the size a row ends up with, on both sides of each boundary', () => {
    expect(rowTier(ROW_NAMES_SCALE)).toBe('names');
    expect(rowTier(ROW_NAMES_SCALE - 0.001)).toBe('marks');
    expect(rowTier(ROW_MARKS_SCALE)).toBe('marks');
    expect(rowTier(ROW_MARKS_SCALE - 0.001)).toBe('none');
    // The PNG of half the size, and a card that shows a third of it.
    expect(rowTier(0.56)).toBe('names');
    expect(rowTier(0.56, 0.5)).toBe('marks');
    expect(rowTier(0.56, 1, 1 / 3)).toBe('none');
    // A Resolution outside its range is taken as the PNG encoder takes it.
    expect(rowTier(1, 0)).toBe('marks');
    expect(rowTier(0.4, 5)).toBe('marks');
  });

  it('draws every port and parameter with its name where they can be read', () => {
    const drawn = rowsIn(picture(IMPORT_TWO));
    expect(drawn).toHaveLength(2);
    expect(drawn[0].left).toEqual(['File', 'File', 'Source', 'Email']);
    expect(drawn[0].right).toEqual(['File']);
    expect(drawn[1].left).toEqual(['SBOL file', 'Namespace', 'Validate', 'Output format']);
    expect(drawn[1].right).toEqual(['Normalized SBOL', 'Summary']);
    for (const { dots, bars } of drawn) expect([...dots, ...bars]).toEqual([]);
  });

  it('draws a dot per port and a bar per parameter where names would be too small', () => {
    const drawn = rowsIn(picture(IMPORT_TWO, { quality: 0.25 }));
    expect(drawn.map(item => [item.texts.length, item.dots.length, item.bars.length])).toEqual([[0, 2, 3], [0, 3, 3]]);
    const [file] = drawn;
    const [x, width] = [num(file.body, 'x'), num(file.body, 'width')];
    expect(file.dots.map(dot => num(dot, 'cx'))).toEqual([x, x + width].map(at => expect.closeTo(at, 0)));
    // As the PNG shows them.
    for (const dot of file.dots) expect(num(dot, 'r') * 0.25).toBeGreaterThanOrEqual(1.49);
    for (const bar of file.bars) expect(num(bar, 'height') * 0.25).toBeCloseTo(1.5, 1);
  });

  it('marks an input that keeps several links with an upright bar, beside its name too, and no other', () => {
    const nodes = [node('report', 'html_report'), node('check', 'data_validator', 500)];
    const pills = (svg: Document) => [...svg.querySelectorAll('g.node-pills rect')];
    const upright = (bar: Element) => num(bar, 'height') / num(bar, 'width');

    const named = picture(wf(nodes), { width: 1600, height: 1000 });
    const [report, check] = rowsIn(named);
    expect(report.left.slice(0, 2)).toEqual(['Images', 'Tables']);
    // Images and tables; the validator's one input has none, and no port has a dot beside its name.
    expect(pills(named)).toHaveLength(2);
    expect(named.querySelectorAll('g.node-rows circle')).toHaveLength(0);
    pills(named).forEach((bar, index) => {
      expect(upright(bar)).toBeCloseTo(1.6, 1);
      const scale = scaleOf(report);
      const middle = num(bar, 'y') + num(bar, 'height') / 2;
      expect(middle).toBeCloseTo(num(report.body, 'y') + (NODE_HEADER_H + 2 + (index + 0.5) * NODE_PIN_H) * scale, 0);
      // It stays clear of the name, which starts 14 canvas pixels in.
      expect(num(bar, 'x') + num(bar, 'width')).toBeLessThan(num(report.texts[index], 'x'));
      expect(num(bar, 'x') + num(bar, 'width') / 2).toBeCloseTo(num(report.body, 'x'), 0);
    });
    expect(check.left.length).toBeGreaterThan(0);

    const marked = picture(wf(nodes), { width: 1600, height: 1000, shownScale: ROW_MARKS_SCALE / scaleOf(report) * 1.2 });
    const [small, other] = rowsIn(marked);
    expect(pills(marked)).toHaveLength(0);
    // The bars of the two inputs stand on the edge, the parameter bars inside.
    expect(small.bars.filter(bar => bar.hasAttribute('rx')).map(bar => Math.round(upright(bar) * 10) / 10)).toEqual([1.6, 1.6]);
    expect(small.dots).toHaveLength(1);
    expect(other.bars.some(bar => bar.hasAttribute('rx'))).toBe(false);
  });

  it('draws the whole picture alike and leaves the bodies empty below that', () => {
    // A second pair far below the first takes the scale to about 0.3, then under 0.25.
    const spread = (y: number) => wf([...IMPORT_TWO.nodes, node('far', 'fastqc', 0, { position: [0, y] })], IMPORT_TWO.edges);
    const marked = rowsIn(picture(spread(1000)));
    expect(marked).toHaveLength(3);
    for (const item of marked) {
      expect(item.texts).toEqual([]);
      expect(item.dots.length).toBeGreaterThan(0);
    }
    const far = spread(1600);
    expect(rowsIn(picture(far))).toEqual([]);
    expect(workflowPicture(far, { objectInfo: catalogue })).toBe(before.renderWorkflowThumbnail(far, { objectInfo: catalogue }));
  });
});

describe('the names of the rows', () => {
  // Every node large enough to read, wherever its template puts it.
  const alone = (item: WorkflowNode, linked: string[]) => wf(
    [{ ...item, position: [0, 0] }, node('from', 'reroute', -60)], linked.map(input => edge('from', 'output', item.id, input)));

  it.each(templates)('are the canvas\'s for every node of %s', (_, workflow) => {
    for (const item of workflow.nodes) {
      const linked = workflow.edges.filter(link => link.to.node === item.id).map(link => link.to.input);
      const rows = nodeBodyRows(item, catalogue[item.type] ?? item.node_info ?? null, linked, catalogue);
      if (item.type === 'note' || item.type === 'group') {
        expect([...rows.inputs, ...rows.outputs, ...rows.fields]).toEqual([]);
        continue;
      }
      const canvas = canvasRows(item, linked);
      expect(rows.inputs.map(row => row.label)).toEqual(canvas.inputs);
      expect(rows.outputs.map(row => row.label)).toEqual(canvas.outputs);
      expect(rows.fields.map(row => row.label)).toEqual(canvas.fields);
      const [drawn] = rowsIn(picture(alone(item, linked)));
      if (!drawn || drawn.texts.length === 0) continue; // a node too tall for the picture
      expectNames(drawn.left, [...canvas.inputs, ...canvas.fields]);
      expectNames(drawn.right, canvas.outputs);
    }
  });

  it('are those of the inner ports on a subgraph', () => {
    const subgraphs = robust.nodes.filter(item => item.type === 'subgraph');
    expect(subgraphs).toHaveLength(5);
    const [drawn] = rowsIn(picture(wf([{ ...subgraphs[0], position: [0, 0] }])));
    expectNames(drawn.left, [...subgraphPortLabels(subgraphs[0], 'input_ports', catalogue).values()]);
    expectNames(drawn.right, [...subgraphPortLabels(subgraphs[0], 'output_ports', catalogue).values()]);
    expect(decode(workflowPicture(wf(subgraphs.slice(0, 1)), { objectInfo: catalogue }))).not.toMatch(/in__|out__/);
  });

  it('are the ports a subgraph has now, not those its metadata was made with', () => {
    const [subgraph] = robust.nodes.filter(item => item.type === 'subgraph');
    const kept = (subgraph.params.input_ports as unknown[]).slice(1);
    const [drawn] = rowsIn(picture(wf([{ ...subgraph, params: { ...subgraph.params, input_ports: kept } }])));
    expect(drawn.left).toHaveLength(kept.length);
  });

  it('are never drawn under 9 pixels, at any Resolution and node text size', () => {
    for (const fontSize of [9, 12, 18]) {
      setSetting('bionodulo.canvas.nodeFontSize', fontSize);
      for (let percent = 50; percent <= 100; percent += 5) {
        for (const { group, texts } of rowsIn(picture(IMPORT_TWO, { quality: percent / 100 }))) {
          if (texts.length) expect(num(group, 'font-size') * percent / 100).toBeGreaterThanOrEqual(9);
        }
      }
    }
  });

  it('are cut with an ellipsis inside their own column', () => {
    const long = { id: 'long', display_name: 'Long', category: 'utility',
      input_types: { required: {
        port: { type: 'FASTQ', label: 'An input whose name is much too long for the node' },
        field: { type: 'INT', label: 'A parameter whose name is much too long for the node' },
      } },
      return_types: ['FASTQ'], return_names: ['an_output_whose_name_is_much_too_long_as_well'] } as unknown as NodeMetadata;
    const [drawn] = rowsIn(picture(wf([node('a', 'long')]), { objectInfo: { long } }));
    const size = num(drawn.group, 'font-size');
    const scale = scaleOf(drawn);
    const width = (text: string) => text.length * size * 0.6 / scale;
    expect([...drawn.left, ...drawn.right].every(name => name.endsWith('…'))).toBe(true);
    expect(width(drawn.left[0]) + width(drawn.right[0])).toBeLessThanOrEqual(220 - 28 - 8 + 0.1);
    // A parameter has its row to itself.
    expect(width(drawn.left[1])).toBeLessThanOrEqual(220 - 28 + 0.1);
    expect(drawn.left[1].length).toBeGreaterThan(drawn.left[0].length);
  });

  it('keep what they need of a row before either is cut, as on the canvas', () => {
    const meta = { id: 'pair', display_name: 'Pair', category: 'utility',
      input_types: { required: { reads: { type: 'FASTQ' } } },
      return_types: ['TSV'], return_names: ['summary_of_all_reads'] } as unknown as NodeMetadata;
    const [drawn] = rowsIn(picture(wf([node('a', 'pair')]), { objectInfo: { pair: meta } }));
    expect([drawn.left, drawn.right]).toEqual([['Reads'], ['Summary of all reads']]);
  });

  it('follow the language only where the canvas does: its own words, not the catalogue\'s', async () => {
    const operations = wf([node('o', 'string_operations', 0, { params: { operation: 'concat' } })]);
    const [english] = rowsIn(picture(operations));
    expect(english.left.at(-1)).toMatch(/^\d+ more$/);
    await setLanguage('es');
    const [spanish] = rowsIn(picture(operations));
    const count = Number(/^\d+/.exec(english.left.at(-1)!)![0]);
    expect(spanish.left.at(-1)).toBe(i18n.t('canvas.params.more', { count }));
    expect(spanish.left.at(-1)).not.toBe(english.left.at(-1));
    expect(spanish.left.slice(0, -1)).toEqual(english.left.slice(0, -1));
  });
});

describe('the places of the rows', () => {
  it('add up to the height every node of the templates is given', () => {
    for (const [name, workflow] of templates) {
      for (const item of workflow.nodes) {
        const meta = catalogue[item.type] ?? item.node_info ?? null;
        if (!meta || item.ui?.height || item.ui?.collapsed || isDrawingOnly(item)) continue;
        const linked = workflow.edges.filter(link => link.to.node === item.id).map(link => link.to.input);
        const { inputs, outputs, fields } = nodeBodyRows(item, meta, linked, catalogue);
        const rows = Math.max(inputs.length, outputs.length) * NODE_PIN_H + fields.reduce((sum, row) => sum + row.height, 0);
        const border = item.type === 'subgraph' ? 4 : 2;
        expect(NODE_HEADER_H + 2 + rows + (fields.length ? NODE_FIELDS_PAD : 0) + border, `${name}: ${item.id}`)
          .toBe(estimateNodeHeight(item, meta, linked));
        // One under the other, without a gap.
        for (const list of [inputs, outputs, fields]) {
          list.slice(1).forEach((row, i) => expect(row.top).toBe(list[i].top + list[i].height));
        }
      }
    }
  });

  it('stay inside a node the user made shorter', () => {
    const tall = node('s', 'sbol_design_import');
    const full = estimateNodeHeight(tall, catalogue.sbol_design_import, []);
    const short = { ...tall, ui: { height: full - 40 } };
    const [drawn] = rowsIn(picture(wf([short])));
    expect(drawn.left).toEqual(['SBOL file', 'Namespace']);
    const bottom = num(drawn.body, 'y') + num(drawn.body, 'height');
    for (const text of drawn.texts) expect(num(text, 'y')).toBeLessThan(bottom);
  });

  it('follow the parameters the canvas shows: all of them, or an opened layer', () => {
    const item = node('o', 'string_operations', 0, { params: { operation: 'concat' } });
    const lengths = [undefined, 'more', 'all'].map(paramsExpanded => {
      const opened = { ...item, ui: { paramsExpanded } } as WorkflowNode;
      const rows = nodeBodyRows(opened, catalogue.string_operations, []);
      expect(rows.fields.map(row => row.label)).toEqual(canvasRows(opened, []).fields);
      return rows.fields.length;
    });
    expect(lengths[1]).toBeGreaterThan(lengths[0]);
    setSetting('bionodulo.canvas.paramDensity', 'all');
    const every = nodeBodyRows(item, catalogue.string_operations, []).fields;
    expect(every.map(row => row.label)).toEqual(canvasRows(item, [], 'all').fields);
    expect(every.every(row => row.key)).toBe(true);
  });

  it('open the advanced layer of every catalogue type as the canvas does', () => {
    for (const [type, meta] of Object.entries(catalogue)) {
      if (meta.visual_only || type === 'reroute') continue;
      for (const paramsExpanded of ['more', 'all'] as const) {
        const item: WorkflowNode = { id: 'n', type, position: [0, 0], params: {}, ui: { paramsExpanded } };
        const { inputs, outputs, fields } = nodeBodyRows(item, meta, []);
        const canvas = canvasRows(item, []);
        expect(fields.map(row => row.label), type).toEqual(canvas.fields);
        expect(inputs.map(row => row.label), type).toEqual(canvas.inputs);
        expect(outputs.map(row => row.label), type).toEqual(canvas.outputs);
        const bottom = Math.max(...[...inputs, ...outputs, ...fields].map(row => row.top + row.height), NODE_HEADER_H + 2);
        expect(bottom + (fields.length ? 8 : 0) + 2, type).toBe(estimateNodeHeight(item, meta, []));
      }
    }
  });
});

describe('the links of a picture', () => {
  const ends = (svg: Document) => [...svg.querySelectorAll('path[fill="none"]')].map(path => {
    const [, y1, y2] = /^M[-\d.]+,([-\d.]+) C.* [-\d.]+,([-\d.]+)$/.exec(path.getAttribute('d')!)!;
    return [Number(y1), Number(y2)];
  });
  const linked = wf(
    [node('text', 'string_primitive'), node('file', 'input_file', 0, { position: [0, 200] }), node('sbol', 'sbol_design_import', 300)],
    [edge('text', 'value', 'sbol', 'namespace'), edge('file', 'file', 'sbol', 'sbol_file')],
  );

  it.each([['names', 1], ['marks', 0.3]])('meet the rows of their ports where rows have %s', (_, quality) => {
    const output = resolveNodeOutputs(catalogue.string_primitive, {})[0].name;
    const workflow = { ...linked, edges: [edge('text', output, 'sbol', 'namespace'), linked.edges[1]] };
    const svg = picture(workflow, { quality });
    const drawn = rowsIn(svg);
    const scale = scaleOf(drawn[0]);
    const middle = (index: number, side: 'inputs' | 'outputs' | 'fields', key: string) => {
      const item = workflow.nodes[index];
      const row = nodeBodyRows(item, catalogue[item.type], index === 2 ? ['namespace', 'sbol_file'] : [])[side].find(entry => entry.key === key)!;
      const half = row.height > 24 ? 11 : row.height / 2;
      return num(drawn[index].body, 'y') + (row.top + half) * scale;
    };
    const [text, file] = ends(svg);
    expect(text[0]).toBeCloseTo(middle(0, 'outputs', output), 0);
    // A linked parameter: its own row.
    expect(text[1]).toBeCloseTo(middle(2, 'fields', 'namespace'), 0);
    expect(file[0]).toBeCloseTo(middle(1, 'outputs', 'file'), 0);
    expect(file[1]).toBeCloseTo(middle(2, 'inputs', 'sbol_file'), 0);
    if (quality < 1) {
      // The link starts in the dot of its port.
      expect(drawn[1].dots.map(dot => num(dot, 'cy'))).toContainEqual(expect.closeTo(file[0], 0));
    }
  });

  it('meet the middle of a node whose rows are not drawn, or that lacks the port', () => {
    const middleOf = (body: Element) => num(body, 'y') + num(body, 'height') / 2;
    const unknown = { ...linked, edges: [edge('text', 'gone', 'sbol', 'gone')] };
    const svg = picture(unknown);
    const drawn = rowsIn(svg);
    expect(ends(svg)[0][0]).toBeCloseTo(middleOf(drawn[0].body), 0);
    expect(ends(svg)[0][1]).toBeCloseTo(middleOf(drawn[2].body), 0);
    // A port whose row does not fit in the height the user gave the node.
    const short = { ...linked, nodes: linked.nodes.map(item => (item.id === 'sbol' ? { ...item, ui: { height: 60 } } : item)) };
    const cutSvg = picture(short);
    expect(ends(cutSvg)[0][1]).toBeCloseTo(middleOf(rowsIn(cutSvg)[2].body), 0);
    expect(workflowPicture(linked, { objectInfo: catalogue, shownScale: 0.1 }))
      .toBe(before.renderWorkflowThumbnail(linked, { objectInfo: catalogue }));
  });
});

describe('what a picture does not show', () => {
  it('no value of a parameter, no path and no text of a note, at any size', () => {
    const secrets = wf([
      node('report', 'ai_report_generator', 0, { params: {
        analysis_data: 'CANARY-TEXT-7f3', report_title: 'CANARY-TITLE', api_key: 'sk-CANARY-7f3', max_tokens: 98765.4321,
      } }),
      node('file', 'input_file', 300, { params: { file: 'C:/Users/alice-canary/reads.fastq', source: 'local' } }),
      node('json', 'custom', 600, {
        params: { config: { token: 'CANARY-JSON' } },
        node_info: { id: 'custom', display_name: 'Custom', category: 'utility', input_types: { required: { config: { type: 'JSON' } } } } as NodeMetadata,
      }),
      node('note', 'note', 900, { params: { text: 'CANARY-NOTE-7f3' } }),
    ]);
    for (const quality of [1, 0.6, 0.25]) {
      const svg = decode(workflowPicture(secrets, { objectInfo: catalogue, quality }));
      expect(svg).not.toMatch(/CANARY|alice-canary|98765/i);
    }
    const alone = rowsIn(picture(wf([secrets.nodes[0]])))[0];
    // The field that is set has its name, as on the canvas.
    expect(alone.left).toContain('API key');
    expect(decode(workflowPicture(wf([secrets.nodes[0]]), { objectInfo: catalogue }))).not.toMatch(/CANARY|98765/i);
  });
});

describe('a picture stays a valid image', () => {
  const NASTY: [name: string, given: string, shown: string][] = [
    ['markup', '</text><script>alert(1)</script>', '</text><script>alert(1)</script>'],
    ['an ampersand and quotes', 'a & b "c"', 'a & b "c"'],
    ['the end of a CDATA section', ']]>', ']]>'],
    ['an image element', '<image href="https://example.invalid/x.png"/>', '<image href="https://example.invalid/x.png"/>'],
    ['a control character', 'be\u0001fore', 'before'],
    ['a lone surrogate', 'ha\ud800lf', 'half'],
  ];

  it.each(NASTY)('with %s in every name', (_, given, shown) => {
    const meta = { id: 'odd', display_name: given, category: 'utility',
      input_types: { required: { port: { type: 'FASTQ', label: given }, field: { type: 'INT', label: given } } },
      return_types: ['FASTQ'], return_names: [given] } as unknown as NodeMetadata;
    const workflow = wf([
      node('named', 'odd', 0, { node_info: meta, ui: { width: 1400 } }),
      node('titled', 'odd', 0, { node_info: meta, position: [0, 200], ui: { title: given, width: 1400 } }),
      node('frame', 'group', 0, { position: [-20, -60], ui: { title: given, width: 1500, height: 500 } }),
    ]);
    const svg = parse(workflowPicture(workflow, { objectInfo: {}, width: 1600, height: 1000 }));
    expect(new Set([...svg.querySelectorAll('*')].map(element => element.tagName)))
      .toEqual(new Set(['svg', 'rect', 'path', 'text', 'g']));
    const texts = words(svg.querySelectorAll('text'));
    // Three titles, and an input and a parameter on each of the two nodes.
    expect(texts.filter(text => text === shown).length).toBeGreaterThanOrEqual(7);
  });

  it.each([[240, 150], [640, 400]])('with titles of emoji that are cut, at %i x %i', (width, height) => {
    const title = '\u{1F9EC}'.repeat(30);
    for (const extra of ['', 'a']) {
      const workflow = wf([
        node('n', 'fastqc', 0, { ui: { title: extra + title } }),
        node('f', 'group', 0, { position: [-20, -60], ui: { title: extra + title, width: 260, height: 300 } }),
      ]);
      const drawn = renderRecentThumbnail(workflow, catalogue);
      expect(drawn).not.toBe('');
      for (const url of [drawn, workflowPicture(workflow, { objectInfo: catalogue, width, height })]) {
        parse(url);
        expect(decode(url)).not.toMatch(/\p{Cs}/u);
      }
    }
  });
});

describe('the nodes that keep their look', () => {
  const special = wf([
    node('note', 'note', 0, { params: { text: 'Read me' } }),
    node('frame', 'group', 300, { ui: { title: 'Phase', width: 200, height: 200 } }),
    node('dot', 'reroute', 520),
    node('closed', 'fastqc', 560, { ui: { collapsed: true } }),
    node('odd', 'no_such_tool', 0, { position: [0, 160], params: { a: 1 } }),
  ], [edge('dot', 'output', 'closed', 'reads')]);

  it('are notes, frames, reroutes, collapsed nodes and nodes of an unknown type', () => {
    expect(workflowPicture(special, { objectInfo: catalogue })).toBe(before.renderWorkflowThumbnail(special, { objectInfo: catalogue }));
    // It is large enough for rows: another node in it has them.
    const more = wf([...special.nodes, node('qc', 'fastqc', 300, { position: [300, 60] })], special.edges);
    expect(rowsIn(picture(more))).toHaveLength(1);
  });

  it('are all nodes before the catalogue has arrived', () => {
    expect(workflowPicture(IMPORT_TWO)).toBe(renderWorkflowThumbnail(IMPORT_TWO));
    expect(workflowPicture(IMPORT_TWO, { objectInfo: {} as ObjectInfo })).toBe(renderWorkflowThumbnail(IMPORT_TWO));
  });
});
