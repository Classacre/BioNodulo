// The picture of a workflow that is large enough to read: the export picture and
// the template cards the browser draws, as a PNG. The nodes come from
// utils/workflowThumbnail; this module draws what their bodies hold, the port and
// parameter rows of the canvas, and encodes the PNG.
//
// The rows are names only, never a value, a note's text or a file path: a
// picture is made to be shown to people who never open the workflow in it. How
// much of a row is drawn follows from how large it ends up (rowTier).
//
// Only code loaded on first use may import this module (the export dialog, the
// template gallery): code of the start-up path must never do so.

import { distinctWidth } from '../components/canvas/portLabels';
import i18n from '../i18n';
import { getSetting } from '../settings/store';
import type { NodeMetadata, ObjectInfo, Workflow, WorkflowNode } from '../types';
import { isDrawingOnly } from './drawingOnly';
import { gathersLinks } from './inputLinks';
import { getVisibleInputSpecs } from './nodeInputVisibility';
import {
  NODE_FIELD_ROW_H, NODE_HEADER_H, NODE_LINKED_ROW_H, NODE_PIN_H, NODE_TEXT_BOX_TEXT_W, NODE_TEXT_LINE_H, NODE_WIDTH,
  getInteractiveWidgetEntries, isInlineFileValueSpec, type WidgetEntry,
} from './nodeLayout';
import { resolveNodeOutputs } from './nodeOutputs';
import { paramLabel } from './paramLabels';
import { drawnParams, partitionParams } from './paramVisibility';
import { getSubgraphPorts, subgraphPortLabels } from './subgraphView';
import { contrastRatio, parseColor } from './typeColors';
import {
  DEFAULT_THEME, drawnWidth, esc, estimateNodeHeight, fieldHeight, renderWorkflowThumbnail,
  type NodeBodyPainter, type RenderOptions, type ThumbnailTheme,
} from './workflowThumbnail';

/** Drawn at this share of the canvas's size or larger, a row has its name: the zoom below which the canvas hides it (LOD_ZOOM). */
export const ROW_NAMES_SCALE = 0.5;
/** From this share on a row has a mark; below it marks would run into each other. */
export const ROW_MARKS_SCALE = 0.25;
/** Two ways to compute one scale can differ in their last bit; a row that stands on a boundary is on its upper side. */
const SCALE_TOLERANCE = 1e-9;
/** No name is drawn smaller than this, in pixels as shown, as no title of a node is. */
const MIN_TEXT_PX = 9;

/** How node rows are drawn: with their names, as port dots and parameter bars, or not at all. */
export type RowTier = 'names' | 'marks' | 'none';

const clampQuality = (quality: number) => Math.max(0.25, Math.min(1, quality));

/**
 * How the rows of a picture are drawn, one answer for all its nodes: from its
 * scale (picture pixels per canvas pixel), the share of its size the PNG
 * keeps (`quality`) and the share it is shown at (`shownScale`).
 */
export function rowTier(scale: number, quality = 1, shownScale = 1): RowTier {
  const drawn = scale * clampQuality(quality) * shownScale + SCALE_TOLERANCE;
  if (drawn >= ROW_NAMES_SCALE) return 'names';
  return drawn >= ROW_MARKS_SCALE ? 'marks' : 'none';
}

/** The sizes of an exported picture before Resolution, all 8:5. */
const SMALLEST_WIDTH = 640;
const LARGEST_WIDTH = 2560;
const heightFor = (width: number) => width * 5 / 8;
/** The Resolution a size is chosen for: the slider's stop where the thumb of its default, 92 %, stands. */
const NAMES_RESOLUTION = 0.9;

/**
 * The size of an exported picture before Resolution: the smallest at which
 * the names of its rows are drawn, the largest when none is. `smallestScale`
 * is the scale the workflow has at the smallest size, undefined when no node
 * of it has a body.
 */
export function pictureSize(smallestScale: number | undefined): { width: number; height: number } {
  let width = SMALLEST_WIDTH;
  if (smallestScale) {
    while (width < LARGEST_WIDTH && rowTier(smallestScale * width / SMALLEST_WIDTH, NAMES_RESOLUTION) !== 'names') width += 8;
  }
  return { width, height: heightFor(width) };
}

/** One row of a node's body, in canvas pixels from the node's top. */
export interface BodyRow {
  /** The port or parameter; empty for a row that opens hidden parameters. */
  key: string;
  label: string;
  top: number;
  height: number;
  /** An input that keeps several links: its port is an upright pill on the canvas. */
  gathers?: true;
}

export interface BodyRows {
  inputs: BodyRow[];
  outputs: BodyRow[];
  /** The parameter rows, "N more" and "Advanced" included. */
  fields: BodyRow[];
}

const NO_ROWS: BodyRows = { inputs: [], outputs: [], fields: [] };

/**
 * The rows the canvas draws on a node, where it draws them: the places
 * estimateNodeHeight adds up. None for a node without a body or without
 * metadata; of a node the user made shorter, those that fit.
 */
export function nodeBodyRows(node: WorkflowNode, meta: NodeMetadata | null, linked: readonly string[], objectInfo: ObjectInfo = {}): BodyRows {
  if (!meta || meta.visual_only || node.ui?.collapsed || isDrawingOnly(node)) return NO_ROWS;
  const params = node.params || {};
  const portRows = (ports: ReadonlyArray<readonly [key: string, label: string]>) => ports.map(([key, label], index) => (
    { key, label, top: NODE_HEADER_H + 2 + index * NODE_PIN_H, height: NODE_PIN_H }));
  let inputs: BodyRow[];
  let outputs: BodyRow[];
  if (node.type === 'subgraph') {
    // As on the canvas, its ports are the ones it stores, named after the inner ports they lead to.
    const named = (side: 'input_ports' | 'output_ports') => {
      const labels = subgraphPortLabels(node, side, objectInfo);
      return portRows(getSubgraphPorts(node, side).map(({ name }) => [name, labels.get(name) ?? name] as const));
    };
    inputs = named('input_ports');
    outputs = named('output_ports');
  } else {
    const fieldKeys = new Set(getInteractiveWidgetEntries(meta, params).map(entry => entry.key));
    const visible = getVisibleInputSpecs(meta, params);
    const specs = { ...visible.required, ...visible.optional };
    inputs = portRows(Object.entries(specs)
      .filter(([key, spec]) => !fieldKeys.has(key) || isInlineFileValueSpec(meta, key, spec))
      .map(([key, spec]) => [key, paramLabel(key, spec)] as const))
      .map(row => (gathersLinks(specs[row.key]) ? { ...row, gathers: true } : row));
    outputs = portRows(resolveNodeOutputs(meta, params).map(({ name }) => [name, paramLabel(String(name))] as const));
  }

  const fields: BodyRow[] = [];
  let top = NODE_HEADER_H + 2 + Math.max(inputs.length, outputs.length) * NODE_PIN_H + 2;
  const add = (key: string, label: string, height: number) => {
    fields.push({ key, label, top, height });
    top += height;
  };
  const textWidth = NODE_TEXT_BOX_TEXT_W + Math.max(0, drawnWidth(node) - NODE_WIDTH);
  // The value only tells how tall its text box is.
  const addParam = ({ key, spec }: WidgetEntry) => add(
    key, paramLabel(key, spec), linked.includes(key) ? NODE_LINKED_ROW_H : fieldHeight(meta, key, spec, params[key], textWidth));
  const density = getSetting('bionodulo.canvas.paramDensity') === 'all' ? 'all' : 'compact';
  const layers = partitionParams(meta, params, linked, density, node.ui?.shownParams);
  const { shown, more, advanced } = layers;
  const expanded = node.ui?.paramsExpanded;
  const open = drawnParams(layers, expanded).length;
  shown.forEach(addParam);
  if (more.length > 0) add('', i18n.t('canvas.params.more', { count: more.length + advanced.length }), NODE_FIELD_ROW_H);
  if (expanded) more.forEach(addParam);
  if (advanced.length > 0 && (more.length === 0 || expanded)) {
    add('', i18n.t('canvas.params.advanced', { count: advanced.length }), NODE_FIELD_ROW_H);
    if (open === shown.length + more.length + advanced.length) advanced.forEach(addParam);
  }

  // A stored height can be too small for the rows, and so can the height a
  // subgraph is given from its metadata when its ports changed since.
  const room = node.ui?.height || (node.type === 'subgraph' ? estimateNodeHeight(node, meta, linked) : Infinity);
  const fit = (rows: BodyRow[]) => rows.filter(row => row.top + row.height <= room);
  return { inputs: fit(inputs), outputs: fit(outputs), fields: fit(fields) };
}

/** Where the name and the mark of a row stand: in its middle, or on the first line of a taller row, over its text box. */
const rowCentre = (row: BodyRow) => row.top + (row.height > NODE_FIELD_ROW_H ? 2 + NODE_TEXT_LINE_H / 2 : row.height / 2);

/** A colour laid over an opaque one, as #rrggbb; null when either cannot be read. */
function over(color: string, under: string): string | null {
  const top = parseColor(color);
  if (!top) return null;
  const text = color.trim();
  const hex = /^#(?:[0-9a-f]{3}([0-9a-f])|[0-9a-f]{6}([0-9a-f]{2}))$/i.exec(text);
  const part = /\(([^()]*)\)/.exec(text)?.[1].split(/[\s,/]+/).filter(Boolean)[3];
  let alpha = 1;
  if (hex) alpha = parseInt(hex[1] ? hex[1] + hex[1] : hex[2], 16) / 255;
  else if (part !== undefined) alpha = Math.max(0, Math.min(1, part.endsWith('%') ? parseFloat(part) / 100 : Number(part)));
  const below = alpha === 1 ? top : parseColor(under);
  if (!below || Number.isNaN(alpha)) return null;
  return `#${top.map((channel, i) => Math.round(channel * alpha + below[i] * (1 - alpha)).toString(16).padStart(2, '0')).join('')}`;
}

/** The muted colour, else the text colour, whichever first has this contrast with a node's body; null when neither has. */
function inkFor(theme: ThumbnailTheme, contrast: number): string | null {
  const body = over(theme.surface, theme.canvas);
  if (!body) return null;
  return [theme.muted, theme.text].find(color => {
    const ink = over(color, body);
    return ink !== null && contrastRatio(ink, body) >= contrast;
  }) ?? null;
}

let measuring: OffscreenCanvasRenderingContext2D | null | undefined;

/**
 * A text's width in the picture's font at `size`. An SVG drawn as an image
 * cannot use the page's web fonts, so the system's sans-serif may draw it
 * where Inter is not installed: the wider of the two counts.
 */
function textMeasure(size: number): (text: string) => number {
  if (measuring === undefined) measuring = typeof OffscreenCanvas === 'undefined' ? null : new OffscreenCanvas(1, 1).getContext('2d');
  const context = measuring;
  if (!context) return text => text.length * size * 0.6;
  return text => Math.max(...['Inter, sans-serif', 'sans-serif'].map(family => {
    context.font = `${size}px ${family}`;
    return context.measureText(text).width;
  }));
}

/** As much of the start of `text`, never all of it, as fits in `room` with an ellipsis; empty when nothing fits. */
function shortened(text: string, room: number, measure: (text: string) => number): string {
  const characters = [...text];
  let fits = 0;
  let tooLong = characters.length;
  const start = (length: number) => `${characters.slice(0, length).join('').trimEnd()}…`;
  while (tooLong - fits > 1) {
    const middle = (fits + tooLong) >> 1;
    if (measure(start(middle)) <= room) fits = middle; else tooLong = middle;
  }
  return fits > 0 ? start(fits) : '';
}

/** `text`, or its start with an ellipsis where it does not fit in `room`. */
const cut = (text: string, room: number, measure: (text: string) => number) => (
  measure(text) <= room ? text : shortened(text, room, measure));

/**
 * `text`, one of a node's port names, cut to `room`. Where the start that fits
 * is also the start of another of `names`, the cut goes into the middle and the
 * end stays, as many whole words of it as no other name with that start ends
 * with ("Transp…TSV"). The canvas cuts such names at the end all the same:
 * there the port has a tooltip and the node can be made wider, a picture has neither.
 */
function cutPort(text: string, room: number, measure: (text: string) => number, names: readonly string[]): string {
  const atEnd = cut(text, room, measure);
  const readsLike = (start: string, end: string) => names.some(name => name !== text && name.startsWith(start) && name.endsWith(end));
  if (!atEnd || atEnd === text || !readsLike(atEnd.slice(0, -1), '')) return atEnd;
  for (const { index } of [...text.matchAll(/[ _-](?=[^ _-])/g)].reverse()) {
    const end = text.slice(index + 1);
    const start = shortened(text.slice(0, index), room - measure(end), measure);
    if (!start) break;
    if (!readsLike(start.slice(0, -1), end)) return start + end;
  }
  return atEnd;
}

/** A port or parameter row keeps this much of the node's edge for its dot, in canvas pixels. */
const GUTTER = 14;
/** The least space between an input's name and an output's on one row. */
const COLUMN_GAP = 8;

export interface BodyPainterOptions {
  objectInfo?: ObjectInfo;
  theme: ThumbnailTheme;
  /** The share of the picture's size its PNG keeps (RenderOptions.quality). */
  quality?: number;
  /** RenderOptions.shownScale. */
  shownScale?: number;
}

/** Draws the port and parameter rows of the nodes of one picture. */
export function nodeBodyPainter({ objectInfo, theme, quality = 1, shownScale = 1 }: BodyPainterOptions): NodeBodyPainter {
  const textInk = inkFor(theme, 4.5);
  const markInk = inkFor(theme, 3);
  // Shown pixels per picture pixel.
  const shown = clampQuality(quality) * shownScale;
  const tierAt = (scale: number): RowTier => {
    const tier = rowTier(scale, quality, shownScale);
    if (tier === 'names' && textInk) return tier;
    return tier !== 'none' && markInk ? 'marks' : 'none';
  };
  const known = new Map<WorkflowNode, BodyRows>();
  const rowsOf = (node: WorkflowNode, meta: NodeMetadata | null, linked: readonly string[]) => {
    let rows = known.get(node);
    if (!rows) known.set(node, rows = nodeBodyRows(node, meta, linked, objectInfo));
    return rows;
  };

  // The mark of an input that keeps several links, on the node's edge: a dot's
  // width and 1.6 times its height, as on the canvas.
  const dotRadius = (scale: number) => Math.max(1.5 / shown, 3 * scale);
  const pill = (item: BodyRow, x: number, y: number, scale: number) => {
    const radius = dotRadius(scale);
    const height = 3.2 * radius;
    return `<rect x="${(x - radius).toFixed(1)}" y="${(y + rowCentre(item) * scale - height / 2).toFixed(1)}" ` +
      `width="${(2 * radius).toFixed(1)}" height="${height.toFixed(1)}" rx="${radius.toFixed(1)}"/>`;
  };

  function names({ inputs, outputs, fields }: BodyRows, x: number, y: number, width: number, scale: number): string {
    // Rounded up to what is written, so that no name is drawn under the floor.
    const size = Math.ceil(Math.max(MIN_TEXT_PX / shown, getSetting('bionodulo.canvas.nodeFontSize') * scale) * 10) / 10;
    const measure = textMeasure(size);
    const gutter = GUTTER * scale;
    const row = width - 2 * gutter;
    const both = row - COLUMN_GAP * scale;
    const portNames = [...inputs, ...outputs].map(port => port.label);
    // What a port's name needs to be told from the node's other port names.
    const need = (port: BodyRow) => distinctWidth([port.label], measure, portNames);
    const text = (item: BodyRow, name: string, end = false) => {
      if (!name) return '';
      // Half the height of a capital under the middle: not every browser hands dominant-baseline down from a group.
      const base = y + rowCentre(item) * scale + size * 0.35;
      return `<text x="${(end ? x + width - gutter : x + gutter).toFixed(1)}" y="${base.toFixed(1)}"${end ? ' text-anchor="end"' : ''}>${esc(name)}</text>`;
    };
    const parts: string[] = [];
    for (let index = 0; index < Math.max(inputs.length, outputs.length); index += 1) {
      const input = inputs[index];
      const output = outputs[index];
      // As on the canvas, a name keeps what it needs before either is cut: half
      // the row, what the other leaves, and what tells it from the node's other
      // names, unless the row cannot give both theirs. The canvas decides that for
      // whole columns; here each row can share its own room.
      let needs = [input ? need(input) : 0, output ? need(output) : 0];
      if (needs[0] + needs[1] > both) needs = [0, 0];
      const roomBeside = (other: BodyRow | undefined, own: number, others: number) => (
        other ? Math.max(own, Math.min(both / 2, both - others), both - measure(other.label)) : row);
      if (input) parts.push(text(input, cutPort(input.label, roomBeside(output, needs[0], needs[1]), measure, portNames)));
      if (output) parts.push(text(output, cutPort(output.label, roomBeside(input, needs[1], needs[0]), measure, portNames), true));
    }
    // No control is drawn beside a parameter's name, so it has the whole row, not only the canvas's label column.
    for (const field of fields) parts.push(text(field, cut(field.label, row, measure)));
    // No other port has a mark beside its name: the pill says what the name does not.
    const pills = markInk ? inputs.filter(input => input.gathers).map(input => pill(input, x, y, scale)).join('') : '';
    return `<g class="node-rows" font-family="Inter, sans-serif" font-size="${size.toFixed(1)}" fill="${esc(textInk!)}">${parts.join('')}</g>` +
      (pills && `<g class="node-pills" fill="${esc(markInk!)}">${pills}</g>`);
  }

  function marks({ inputs, outputs, fields }: BodyRows, x: number, y: number, width: number, scale: number): string {
    const radius = dotRadius(scale).toFixed(1);
    const dot = (item: BodyRow, cx: number) =>
      `<circle cx="${cx.toFixed(1)}" cy="${(y + rowCentre(item) * scale).toFixed(1)}" r="${radius}"/>`;
    const thick = 1.5 / shown;
    const bar = (item: BodyRow) => {
      const length = width * (item.key ? 0.4 : 0.2) - GUTTER * scale;
      return length <= 0 ? '' : `<rect x="${(x + GUTTER * scale).toFixed(1)}" y="${(y + rowCentre(item) * scale - thick / 2).toFixed(1)}" ` +
        `width="${length.toFixed(1)}" height="${thick.toFixed(1)}"/>`;
    };
    return `<g class="node-rows" fill="${esc(markInk!)}">${inputs.map(item => (item.gathers ? pill(item, x, y, scale) : dot(item, x))).join('')}` +
      `${outputs.map(item => dot(item, x + width)).join('')}${fields.map(bar).join('')}</g>`;
  }

  return {
    rows(node, meta, linked, x, y, width, scale) {
      const tier = tierAt(scale);
      if (tier === 'none') return '';
      const rows = rowsOf(node, meta, linked);
      if (rows.inputs.length + rows.outputs.length + rows.fields.length === 0) return '';
      return (tier === 'names' ? names : marks)(rows, x, y, width, scale);
    },
    anchor(node, meta, linked, port, side, scale) {
      if (!port || tierAt(scale) === 'none') return undefined;
      const { inputs, outputs, fields } = rowsOf(node, meta, linked);
      const row = (side === 'out' ? outputs : [...inputs, ...fields]).find(item => item.key === port);
      return row && rowCentre(row);
    },
  };
}

/** The colours of the palette the editor shows now, for a picture that should look like the canvas. */
export function appThumbnailTheme(): ThumbnailTheme {
  if (typeof document === 'undefined') return DEFAULT_THEME;
  const style = getComputedStyle(document.documentElement);
  const token = (name: string, fallback: string) => style.getPropertyValue(`--${name}`).trim() || fallback;
  return {
    canvas: token('canvas', DEFAULT_THEME.canvas),
    surface: token('surface', DEFAULT_THEME.surface),
    text: token('text', DEFAULT_THEME.text),
    muted: token('muted', DEFAULT_THEME.muted),
    border: token('border', DEFAULT_THEME.border),
  };
}

/** The workflow as an SVG data URL whose nodes have their rows where they are large enough. */
export function workflowPicture(workflow: Workflow, options: RenderOptions = {}): string {
  const { objectInfo, theme = DEFAULT_THEME, quality, shownScale } = options;
  return renderWorkflowThumbnail(workflow, { ...options, body: nodeBodyPainter({ objectInfo, theme, quality, shownScale }) });
}

/** The picture an export saves, at its size before Resolution. */
export interface ExportPicture {
  svg: string;
  width: number;
  height: number;
}

/**
 * The workflow with a description on every subgraph that has none (a shared
 * room keeps none, and the catalogue has no entry for the type), made from the
 * ports the subgraph stores. Their type is one no parameter has.
 */
function withSubgraphsDescribed(workflow: Workflow, objectInfo: ObjectInfo | undefined): Workflow {
  const nodes = workflow.nodes || [];
  const bare = (node: WorkflowNode) => node.type === 'subgraph' && !objectInfo?.subgraph && !node.node_info;
  if (!nodes.some(bare)) return workflow;
  const describe = (node: WorkflowNode): NodeMetadata => {
    const outputs = getSubgraphPorts(node, 'output_ports');
    return {
      id: 'subgraph', display_name: '', category: '',
      input_types: { required: Object.fromEntries(getSubgraphPorts(node, 'input_ports').map(({ name }) => [name, { type: 'ANY' }])) },
      return_types: outputs.map(() => 'ANY'),
      return_names: outputs.map(({ name }) => name),
    };
  };
  return { ...workflow, nodes: nodes.map(node => (bare(node) ? { ...node, node_info: describe(node) } : node)) };
}

/** The scale the renderer gives the workflow at the smallest size; undefined when no node has a body. */
function smallestScaleOf(workflow: Workflow, objectInfo: ObjectInfo | undefined): number | undefined {
  let found: number | undefined;
  renderWorkflowThumbnail(workflow, {
    width: SMALLEST_WIDTH,
    height: heightFor(SMALLEST_WIDTH),
    objectInfo,
    body: {
      rows: (_node, _meta, _linked, _x, _y, _width, scale) => { found = scale; return ''; },
      anchor: () => undefined,
    },
  });
  return found;
}

/** The workflow as an SVG data URL, as large as the names of its rows need (see pictureSize). */
export function exportPicture(workflow: Workflow, options: Omit<RenderOptions, 'width' | 'height'> = {}): ExportPicture {
  const described = withSubgraphsDescribed(workflow, options.objectInfo);
  const size = pictureSize(smallestScaleOf(described, options.objectInfo));
  return { svg: workflowPicture(described, { ...options, ...size, wholeTitles: true }), ...size };
}

/**
 * Rasterise an SVG data URL to a PNG data URL. The canvas here is used purely
 * as an image encoder (it draws a fully-formed SVG image), not as a graph
 * renderer. Needed by the paths that embed the workflow JSON into PNG metadata.
 */
function rasterizeSvgToPng(
  svgDataUrl: string,
  options: { width?: number; height?: number; background?: string; timeoutMs?: number; signal?: AbortSignal } = {},
): Promise<string> {
  return new Promise((resolve, reject) => {
    const img = new Image();
    // Guard against an <img> that never fires load/error (which would strand
    // callers like ExportModal in a stuck loading state).
    const timer = setTimeout(() => {
      img.onload = img.onerror = null;
      reject(new Error('Timed out rasterising SVG thumbnail'));
    }, options.timeoutMs ?? 10_000);
    img.onload = () => {
      clearTimeout(timer);
      // Encoding is the expensive part: a picture nobody waits for any more is not drawn.
      if (options.signal?.aborted) { reject(options.signal.reason); return; }
      const width = options.width ?? img.width ?? 640;
      const height = options.height ?? img.height ?? 400;
      const canvas = document.createElement('canvas');
      canvas.width = width;
      canvas.height = height;
      const ctx = canvas.getContext('2d');
      if (!ctx) { reject(new Error('Canvas 2D context unavailable')); return; }
      if (options.background) {
        ctx.fillStyle = options.background;
        ctx.fillRect(0, 0, width, height);
      }
      ctx.drawImage(img, 0, 0, width, height);
      const png = canvas.toDataURL('image/png');
      // Gives the pixels back now (up to 16 MB), not at the next garbage collection.
      canvas.width = canvas.height = 0;
      resolve(png);
    };
    img.onerror = () => {
      clearTimeout(timer);
      reject(new Error('Failed to rasterise SVG thumbnail'));
    };
    img.src = svgDataUrl;
  });
}

/** A picture as a PNG data URL, at the share of its size and on the background the options ask for. */
function pictureToPng({ svg, width, height }: ExportPicture, options: RenderOptions, signal?: AbortSignal): Promise<string> {
  const scale = clampQuality(options.quality ?? 1);
  return rasterizeSvgToPng(svg, {
    width: Math.round(width * scale),
    height: Math.round(height * scale),
    background: options.transparent ? undefined : (options.background ?? (options.theme ?? DEFAULT_THEME).canvas),
    signal,
  });
}

/**
 * Convenience: render the workflow and rasterise it to a PNG data URL in one
 * step, for callers that need real PNG bytes (export download, template embed).
 */
export async function renderWorkflowThumbnailPng(workflow: Workflow, options: RenderOptions = {}): Promise<string> {
  return pictureToPng({ svg: workflowPicture(workflow, options), width: options.width ?? 640, height: options.height ?? 400 }, options);
}

/**
 * The picture the export saves, as a PNG data URL. Rejects without encoding it
 * when `signal` is aborted before its image has loaded.
 */
export async function renderExportPicturePng(
  workflow: Workflow, { signal, ...options }: Omit<RenderOptions, 'width' | 'height'> & { signal?: AbortSignal } = {},
): Promise<string> {
  return pictureToPng(exportPicture(workflow, options), options, signal);
}
