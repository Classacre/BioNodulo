// The picture the export saves: as large as the names of its nodes need, by the
// scale and the rule the renderer itself uses, port names that stay apart when
// they are cut, a subgraph that has lost its description, and what becomes of a
// render nobody waits for any more.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import rawMetadata from '../../../bionodulo/nodes/node_metadata.json';
import { downloadExport, exportSpec, DEFAULT_EXPORT_OPTIONS } from '../features/export/exportSpecs';
import { workflowForFile } from '../features/workflow/workflowFile';
import { normalizeObjectInfo } from '../hooks/data/useObjectInfo';
import { setLanguage } from '../i18n';
import type { NodeMetadata, ObjectInfo, Workflow, WorkflowEdge, WorkflowNode } from '../types';
import { resolveNodeOutputs } from '../utils/nodeOutputs';
import { extractWorkflowFromPng } from '../utils/pngMetadata';
import { getSubgraphPorts } from '../utils/subgraphView';
import { exportPicture, pictureSize, renderExportPicturePng, rowTier, workflowPicture } from '../utils/workflowPicture';

const catalogue = normalizeObjectInfo(rawMetadata);
const templates = Object.entries(import.meta.glob<Workflow>('../../../templates/*.json', { eager: true, import: 'default' }))
  .map(([path, workflow]) => [path.split('/').at(-1)!.replace(/\.json$/, ''), workflow] as const);
const robust = templates.find(([id]) => id === 'robust_designer')![1];
/** The templates whose names would need a picture larger than the largest. */
const TOO_LARGE = ['robust_designer', 'variant_calling_pipeline', 'wgs_variant_pipeline'];

const wf = (nodes: WorkflowNode[], edges: WorkflowEdge[] = []) => (
  { id: 'wf', version: '2.0', app: 'bionodulo', name: 'Size', nodes, edges }) as unknown as Workflow;
const node = (id: string, type: string, extra: Partial<WorkflowNode> = {}): WorkflowNode => (
  { id, type, position: [0, 0], params: {}, ...extra });

/** `count` nodes of the catalogue in a grid, 300 x 360 px apart, linked in a chain. */
function grid(count: number): Workflow {
  const types = Object.keys(catalogue).filter(id => !['group', 'note', 'reroute', 'subgraph'].includes(id)).slice(0, 400);
  const columns = Math.ceil(Math.sqrt(count * 1.6));
  const nodes = Array.from({ length: count }, (_, i) => node(`n${i}`, types[(i * 37) % types.length], {
    position: [(i % columns) * 300, Math.floor(i / columns) * 360],
  }));
  return wf(nodes, nodes.slice(1).flatMap<WorkflowEdge>((item, i) => {
    const [output] = resolveNodeOutputs(catalogue[nodes[i].type], {});
    return output ? [{ id: `e${i}`, from: { node: nodes[i].id, output: output.name }, to: { node: item.id, input: 'x' } }] : [];
  }));
}

const parse = (url: string) => new DOMParser().parseFromString(decodeURIComponent(url.slice(url.indexOf(',') + 1)), 'image/svg+xml');
const rowGroups = (url: string) => [...parse(url).querySelectorAll('g.node-rows')];
const hasNames = (url: string) => rowGroups(url).some(group => group.querySelector('text'));
const words = (elements: Element[]) => elements.map(element => element.textContent!);
const sizeOf = ({ width, height }: { width: number; height: number }) => `${width}x${height}`;

beforeEach(async () => { await setLanguage('en'); });

describe('the size chosen for a scale', () => {
  it('is the smallest one without a scale and where names are drawn already, the largest where they never are', () => {
    for (const scale of [undefined, 0, NaN, 0.56, 3]) expect(sizeOf(pictureSize(scale)), String(scale)).toBe('640x400');
    expect(sizeOf(pictureSize(0.05))).toBe('2560x1600');
  });

  it('is 8:5 in steps of 8 by 5 pixels, within the limits, and never grows with the scale', () => {
    let last = Infinity;
    for (let step = 1; step <= 7000; step += 1) {
      const { width, height } = pictureSize(step / 10_000);
      expect(width % 8).toBe(0);
      expect(height).toBe(width * 5 / 8);
      expect(width).toBeGreaterThanOrEqual(640);
      expect(width).toBeLessThanOrEqual(Math.min(2560, last));
      last = width;
    }
    expect(last).toBe(640);
  });

  // Whole and fractional widths of a workflow whose names stand exactly on the boundary at 90 %.
  it.each([[1238.4, 688], [1310.4, 728], [3888, 2160]])('agrees with the renderer on a tie: %d canvas pixels', (extent, expected) => {
    const { width } = pictureSize(640 / extent);
    expect(width).toBe(expected);
    expect(rowTier(width / extent, 0.9)).toBe('names');
  });
});

describe('the exported picture', () => {
  it.each(templates)('of %s has names from 90 % Resolution on, or is as large as it gets', (id, workflow) => {
    for (const quality of [0.9, 0.92, 0.95, 1]) {
      const picture = exportPicture(workflow, { objectInfo: catalogue, quality });
      expect(hasNames(picture.svg), `names at ${quality}`).toBe(!TOO_LARGE.includes(id));
      if (TOO_LARGE.includes(id)) expect(sizeOf(picture)).toBe('2560x1600');
      const svg = parse(picture.svg).documentElement;
      expect([svg.getAttribute('width'), svg.getAttribute('height')]).toEqual([String(picture.width), String(picture.height)]);
    }
    const { width, height } = exportPicture(workflow, { objectInfo: catalogue, quality: 0.9 });
    if (width > 640 && !TOO_LARGE.includes(id)) {
      const smaller = workflowPicture(workflow, { objectInfo: catalogue, quality: 0.9, width: width - 8, height: height - 5 });
      expect(hasNames(smaller), 'one step smaller').toBe(false);
    }
  });

  it.each([...templates, ['200 nodes', grid(200)] as const])('of %s has a size of its own that Resolution only shrinks', (_, workflow) => {
    const at100 = exportPicture(workflow, { objectInfo: catalogue, quality: 1 });
    for (let percent = 50; percent < 100; percent += 5) {
      expect(sizeOf(exportPicture(workflow, { objectInfo: catalogue, quality: percent / 100 })), `${percent} %`).toBe(sizeOf(at100));
    }
  });

  it('stays small without a node that has a body', () => {
    const apart = (type: string) => wf([node('a', type), node('b', type, { position: [9000, 9000] })]);
    for (const workflow of [wf([]), apart('note'), apart('group'), apart('reroute')]) {
      expect(sizeOf(exportPicture(workflow, { objectInfo: catalogue }))).toBe('640x400');
    }
    expect(sizeOf(exportPicture(apart('fastqc'), { objectInfo: catalogue }))).toBe('2560x1600');
  });

  it.each([...templates, ['200 nodes', grid(200)] as const])('of %s stays a small SVG', (_, workflow) => {
    for (const quality of [1, 0.92]) {
      expect(exportPicture(workflow, { objectInfo: catalogue, quality }).svg.length).toBeLessThan(320 * 1024);
    }
  });
});

describe('port names that are cut', () => {
  const NODE_WIDTH = 220;
  const meta = (inputs: string[], outputs: string[]) => ({
    id: 'ports', display_name: 'Ports', category: 'utility',
    input_types: { required: Object.fromEntries(inputs.map((label, i) => [`in${i}`, { type: 'FASTQ', label }])) },
    return_types: outputs.map(() => 'FASTQ'), return_names: outputs,
  }) as unknown as NodeMetadata;

  /** The names on the one node of a picture, by row; checks that the two of a row do not touch. */
  function drawn(inputs: string[], outputs: string[]) {
    const [group] = rowGroups(workflowPicture(wf([node('a', 'ports')]), { objectInfo: { ports: meta(inputs, outputs) } }));
    const texts = [...group.querySelectorAll('text')];
    const left = words(texts.filter(text => !text.hasAttribute('text-anchor')));
    const right = words(texts.filter(text => text.hasAttribute('text-anchor')));
    const scale = Number(group.previousElementSibling!.previousElementSibling!.getAttribute('width')) / NODE_WIDTH;
    const width = (text: string) => text.length * Number(group.getAttribute('font-size')) * 0.6 / scale;
    left.slice(0, right.length).forEach((name, row) => {
      expect(width(name) + width(right[row]), `"${name}" and "${right[row]}"`).toBeLessThanOrEqual(NODE_WIDTH - 28 - 8 + 0.1);
    });
    return { left, right };
  }

  it('stay different where the row has room to tell them apart', () => {
    const { left, right } = drawn(['Adapter for read 1', 'Adapter for read 2'], ['trimmed_reads_first', 'report_as_html_page']);
    expect(left).toEqual(['Adapter for read 1', 'Adapter for read 2']);
    expect(right[0]).toMatch(/^T.*…$/);
    expect(right[1]).toMatch(/^R.*…$/);
  });

  it('stay different whatever another row of the node holds', () => {
    const long = 'a_result_whose_name_is_far_too_long_for_a_node';
    const { left } = drawn(
      ['Reads', 'Adapter for read 1', 'Adapter for read 2'],
      // The first and the last can be told apart only by their ends, which no row has room for.
      [`${long}_one`, 'trimmed_reads', 'summary_report', `${long}_two`],
    );
    expect(left).toEqual(['Reads', 'Adapter for read 1', 'Adapter for read 2']);
  });

  it('share a row equally when it cannot tell both apart', () => {
    const { left, right } = drawn(
      ['An input that is told apart late 1', 'An input that is told apart late 2'],
      ['output_that_is_told_apart_late_1', 'output_that_is_told_apart_late_2'],
    );
    expect(Math.abs(left[0].length - right[0].length)).toBeLessThanOrEqual(1);
  });
});

describe('a subgraph without its description', () => {
  const subgraphs = robust.nodes.filter(item => item.type === 'subgraph');
  // As a shared room hands a node on.
  const bare = ({ node_info: _nodeInfo, ...item }: WorkflowNode): WorkflowNode => ({ ...item, position: [0, 0] });

  it.each(subgraphs.map(item => [item.id, item] as const))('is drawn as with it: %s', (_, item) => {
    const without = wf([bare(item)]);
    const copy = structuredClone(without);
    const picture = exportPicture(without, { objectInfo: catalogue });
    expect(picture).toEqual(exportPicture(wf([{ ...item, position: [0, 0] }]), { objectInfo: catalogue }));
    const [group] = rowGroups(picture.svg);
    expect(group.querySelectorAll('text')).toHaveLength(
      getSubgraphPorts(item, 'input_ports').length + getSubgraphPorts(item, 'output_ports').length);
    // The workflow itself is what the file carries.
    expect(without).toEqual(copy);
  });

  it('has an empty body when it stores no ports either', () => {
    for (const params of [{}, { input_ports: 'x', output_ports: [null, {}] }]) {
      expect(rowGroups(exportPicture(wf([node('s', 'subgraph', { params })]), { objectInfo: catalogue }).svg)).toEqual([]);
    }
  });

  it('keeps the colour and the title it has, and a description of the catalogue comes first', () => {
    const untitled = wf([node('s', 'subgraph')]);
    const header = (url: string) => {
      const svg = parse(url);
      return [svg.querySelector('path')!.getAttribute('fill'), svg.querySelector('text')!.textContent];
    };
    expect(header(exportPicture(untitled, { objectInfo: catalogue }).svg)).toEqual(header(workflowPicture(untitled, { objectInfo: catalogue })));
    const known = { ...catalogue, subgraph: { id: 'subgraph', display_name: 'Known', category: 'utility' } } as ObjectInfo;
    expect(exportPicture(untitled, { objectInfo: known }).svg).toBe(workflowPicture(untitled, { objectInfo: known }));
  });
});

describe('encoding the exported picture', () => {
  // The canvas and the image decoder are the browser's; what is asked of them is what these tests read.
  const ONE_PIXEL_PNG = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==';
  let images: { onload: (() => void) | null; src: string }[];
  let encoded: string[];
  let canvases: HTMLCanvasElement[];

  beforeEach(() => {
    images = [];
    encoded = [];
    canvases = [];
    vi.stubGlobal('Image', class {
      onload: (() => void) | null = null;
      onerror: (() => void) | null = null;
      src = '';
      constructor() { images.push(this); }
    });
    vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockImplementation(function (this: HTMLCanvasElement) {
      canvases.push(this);
      return { fillRect() {}, drawImage() {} } as never;
    });
    vi.spyOn(HTMLCanvasElement.prototype, 'toDataURL').mockImplementation(function (this: HTMLCanvasElement) {
      encoded.push(`${this.width}x${this.height}`);
      return ONE_PIXEL_PNG;
    });
  });
  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it('gives the file the share of the picture\'s size that Resolution asks for, and lets go of the canvas', async () => {
    const rna = templates.find(([id]) => id === 'rna_seq_pipeline')![1];
    const files = [];
    for (const quality of [1, 0.92, 0.9, 0.85, 0.5]) {
      const png = renderExportPicturePng(rna, { objectInfo: catalogue, quality });
      images.at(-1)!.onload!();
      await png;
      files.push(encoded.at(-1));
    }
    expect(files).toEqual(['2160x1350', '1987x1242', '1944x1215', '1836x1148', '1080x675']);
    expect(canvases.map(({ width, height }) => [width, height])).toEqual(files.map(() => [0, 0]));
  });

  it('makes no canvas for a render that is no longer wanted when its image has loaded', async () => {
    const wanted = new AbortController();
    const png = renderExportPicturePng(wf([node('a', 'fastqc')]), { objectInfo: catalogue, signal: wanted.signal });
    wanted.abort();
    images[0].onload!();
    await expect(png).rejects.toBe(wanted.signal.reason);
    expect(canvases).toEqual([]);
    expect(encoded).toEqual([]);
  });

  it('puts the workflow into the file as it is, not as it was described for the picture', async () => {
    const [subgraph] = robust.nodes.filter(item => item.type === 'subgraph');
    const { node_info: _nodeInfo, ...stored } = subgraph;
    const workflow = wf([stored]);
    let saved: Blob | undefined;
    vi.spyOn(URL, 'createObjectURL').mockImplementation(blob => { saved = blob as Blob; return 'blob:x'; });
    vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => undefined);
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => undefined);
    const image = exportSpec('image').generate(workflow, DEFAULT_EXPORT_OPTIONS, { objectInfo: catalogue });
    images[0].onload!();
    downloadExport(exportSpec('image'), await image, workflow, DEFAULT_EXPORT_OPTIONS, catalogue);
    const bytes = await new Promise<Uint8Array>(resolve => {
      const reader = new FileReader();
      reader.onload = () => resolve(new Uint8Array(reader.result as ArrayBuffer));
      reader.readAsArrayBuffer(saved!);
    });
    const restored = extractWorkflowFromPng(bytes)!;
    expect(restored.nodes).toEqual(JSON.parse(JSON.stringify(workflowForFile(workflow).nodes)));
    expect(restored.nodes[0]).not.toHaveProperty('node_info');
  });
});
