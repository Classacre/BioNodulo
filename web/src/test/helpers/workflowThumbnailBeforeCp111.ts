// Frozen copy of the thumbnail renderer from before node bodies could hold rows: web/src/utils/workflowThumbnail.ts at
// baa7ad0b, verbatim below the marker line except its import paths (src/test/workflowPictureUnchanged.test.ts measures
// the current renderer against it). Never edit it.
// --- verbatim from baa7ad0b:web/src/utils/workflowThumbnail.ts ---
// Render a workflow JSON to a thumbnail with no dependency on the live canvas
// component, so recents, template cards, and the export modal can produce a
// preview without the React Flow canvas being mounted.
//
// The graph is drawn declaratively as an SVG string (matching the React Flow
// DOM aesthetic, with the canvas's node colours and sizes from utils/nodeColor
// and utils/nodeLayout) — there is NO Canvas2D node renderer here. For the paths that
// need real PNG bytes (the export download + template drag-drop, which embed
// the workflow JSON as a PNG tEXt chunk for the Python `workflow_embed.py`
// interop), `rasterizeSvgToPng` converts the SVG to a PNG using an <img> +
// one-shot canvas purely for image encoding.

import type { InputSpec, NodeMetadata, ObjectInfo, Workflow, WorkflowNode } from '../../types';
import i18n from '../../i18n';
import { getSetting } from '../../settings/store';
import { GROUP_DEFAULT_COLOR, GROUP_DEFAULT_SIZE, nodeColor } from '../../utils/nodeColor';
import { getVisibleInputSpecs } from '../../utils/nodeInputVisibility';
import {
  NODE_FIELD_ROW_H, NODE_FIELDS_PAD, NODE_FILE_FIELD_H, NODE_HEADER_H, NODE_LINKED_ROW_H, NODE_NOTE_PAD, NODE_NOTE_TEXT_W,
  NODE_NOTE_WIDTH, NODE_PIN_H, NODE_TEXT_BOX_TEXT_W, NODE_TEXT_FIELD_H, NODE_TEXT_LINE_H, NODE_TEXT_MAX_LINES, NODE_WIDTH,
  formatJsonWidgetValue, getInteractiveWidgetEntries, isInlineFileValueSpec, wrappedLineCount,
} from '../../utils/nodeLayout';
import { resolveNodeOutputs } from '../../utils/nodeOutputs';
import { drawnParams, partitionParams } from '../../utils/paramVisibility';
import { frameTitleColor, parseColor, textColorOn } from '../../utils/typeColors';

const WIDGET_BLOCK_PAD = 8;

function isNote(node: WorkflowNode): boolean { return node.type === 'note'; }
function isReroute(node: WorkflowNode): boolean { return node.type === 'reroute'; }
function isFrame(node: WorkflowNode): boolean { return node.type === 'group'; }

/**
 * The width a node is drawn at on the canvas: the width stored on it (given
 * when it was added, or by resizing), else the default (a reroute is drawn
 * larger here, to be seen).
 */
function drawnWidth(node: WorkflowNode): number {
  if (isReroute(node)) return 40;
  if (isFrame(node)) return node.ui?.width ?? GROUP_DEFAULT_SIZE.width;
  if (typeof node.ui?.width === 'number' && node.ui.width > 0) return node.ui.width;
  return isNote(node) ? NODE_NOTE_WIDTH : NODE_WIDTH;
}

/** `textWidth`: what a text box wraps its text in on this node, which grows with the node. */
function fieldHeight(meta: NodeMetadata, key: string, spec: InputSpec, value: unknown, textWidth: number): number {
  if (spec.multiline || spec.type === 'JSON') {
    const lines = wrappedLineCount(formatJsonWidgetValue(value ?? spec.default), textWidth);
    return NODE_TEXT_FIELD_H + (Math.min(lines, NODE_TEXT_MAX_LINES) - 1) * NODE_TEXT_LINE_H;
  }
  return isInlineFileValueSpec(meta, key, spec) ? NODE_FILE_FIELD_H : NODE_FIELD_ROW_H;
}

/**
 * The height of a node as the canvas draws it: its port rows and the
 * parameters its body shows ("N more" and "Advanced" closed or open). A node
 * whose type is not in the catalogue is guessed from its stored values.
 */
export function estimateNodeHeight(node: WorkflowNode, meta: NodeMetadata | null, linked: readonly string[]): number {
  if (isReroute(node)) return 20;
  if (node.ui?.collapsed) return NODE_HEADER_H;
  if (node.ui?.height) return node.ui.height;
  if (isNote(node)) {
    const lines = wrappedLineCount(String(node.params?.text || ''), NODE_NOTE_TEXT_W);
    // The header, the note's border, and its text with the padding around it.
    return NODE_HEADER_H + 2 + NODE_NOTE_PAD + lines * NODE_TEXT_LINE_H;
  }
  const params = node.params || {};
  if (meta) {
    const density = getSetting('bionodulo.canvas.paramDensity') === 'all' ? 'all' : 'compact';
    const layers = partitionParams(meta, params, linked, density, node.ui?.shownParams);
    const expanded = node.ui?.paramsExpanded;
    const toggles = (layers.more.length > 0 ? 1 : 0)
      + (layers.advanced.length > 0 && (layers.more.length === 0 || expanded) ? 1 : 0);
    const textWidth = NODE_TEXT_BOX_TEXT_W + Math.max(0, drawnWidth(node) - NODE_WIDTH);
    // A linked parameter is a label and a "linked" pill, whatever its field would be.
    const fields = drawnParams(layers, expanded).reduce((sum, { key, spec }) =>
      sum + (linked.includes(key) ? NODE_LINKED_ROW_H : fieldHeight(meta, key, spec, params[key], textWidth)), 0)
      + toggles * NODE_FIELD_ROW_H;
    const fieldKeys = new Set(getInteractiveWidgetEntries(meta, params).map(entry => entry.key));
    const visible = getVisibleInputSpecs(meta, params);
    const inputs = Object.entries({ ...visible.required, ...visible.optional })
      .filter(([key, spec]) => !fieldKeys.has(key) || isInlineFileValueSpec(meta, key, spec)).length;
    const ports = Math.max(inputs, resolveNodeOutputs(meta, params).length) * NODE_PIN_H;
    // The port rows' padding above them, and the node's border (2 px wide on a subgraph).
    const border = node.type === 'subgraph' ? 4 : 2;
    return NODE_HEADER_H + 2 + ports + (fields ? fields + NODE_FIELDS_PAD : 0) + border;
  }
  let interactive = 0;
  for (const value of Object.values(params)) {
    if (value !== '' && value !== undefined && value !== null && typeof value !== 'object') interactive += 1;
  }
  interactive = Math.min(interactive, 8);
  const io = 3 * NODE_PIN_H;
  const widgetBlock = interactive ? interactive * NODE_FIELD_ROW_H + WIDGET_BLOCK_PAD : 0;
  return NODE_HEADER_H + io + widgetBlock + 24;
}

// Escape text for inclusion in SVG element bodies / attribute values.
function esc(text: string): string {
  return text
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

/** The colours a thumbnail is drawn in. */
export interface ThumbnailTheme {
  /** Behind the graph, unless the image is transparent. */
  canvas: string;
  /** A node's body. */
  surface: string;
  /** A note's title. */
  text: string;
  /** Links, and the text of an empty workflow. */
  muted: string;
  /** The image's outline. */
  border: string;
}

// What a thumbnail looked like before it could take the app's colours: the
// recents and template cards keep it.
const DEFAULT_THEME: ThumbnailTheme = {
  canvas: '#0f172a', surface: 'rgba(30,41,59,0.9)', text: '#ffffff', muted: '#94a3b8', border: 'rgba(45,212,191,0.35)',
};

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

export interface RenderOptions {
  width?: number;
  height?: number;
  background?: string;
  /**
   * PNG resolution multiplier (SVG is vector, so this only affects the
   * rasterised PNG output via `renderWorkflowThumbnailPng`). 1.0 keeps the
   * requested width/height; 0.5 halves them, etc. Clamped to [0.25, 1].
   */
  quality?: number;
  /**
   * When `true`, the background fill is skipped and the SVG stays transparent.
   * Useful for embedding the thumbnail in slide decks / docs.
   */
  transparent?: boolean;
  /**
   * The node catalogue. Saved workflows and templates mostly carry no node
   * metadata, so without it a node is coloured from its type name alone and
   * its height is guessed; with it, nodes have the colour and size of the canvas.
   */
  objectInfo?: ObjectInfo;
  /** The colours to draw in; the dark look of the recents and template cards when left out. */
  theme?: ThumbnailTheme;
}

// Compact SVG thumbnail used to stamp recents in localStorage. SVG is plain
// text, so a small graph serialises to a few KB — well under the origin quota
// even across the full recents list.
export function renderRecentThumbnail(workflow: Workflow, objectInfo?: ObjectInfo): string {
  try {
    return renderWorkflowThumbnail(workflow, { width: 240, height: 150, objectInfo });
  } catch {
    return '';
  }
}

/**
 * Render the workflow to an inline SVG data URL. Synchronous and safe to use
 * directly as an `<img src>`; call `rasterizeSvgToPng` on the result when real
 * PNG bytes are required (e.g. the workflow-embedded export download).
 */
export function renderWorkflowThumbnail(workflow: Workflow, options: RenderOptions = {}): string {
  const width = Math.max(64, options.width ?? 640);
  const height = Math.max(64, options.height ?? 400);
  const transparent = options.transparent === true;
  const theme = options.theme ?? DEFAULT_THEME;
  const background = transparent ? null : (options.background ?? theme.canvas);
  // Frame titles are tuned for the background the image will have. A
  // transparent image usually lands on a light page (a figure, a slide).
  const titleMode = background === null || textColorOn(background) !== '#ffffff' ? 'light' : 'dark';

  const body: string[] = [];
  if (background) {
    body.push(`<rect width="${width}" height="${height}" fill="${esc(background)}"/>`);
  }

  const nodes = workflow.nodes || [];
  if (nodes.length === 0) {
    body.push(
      `<text x="${width / 2}" y="${height / 2}" text-anchor="middle" dominant-baseline="middle" font-family="Inter, sans-serif" font-size="14" fill="${esc(theme.muted)}">` +
      `${esc(i18n.t('workflowThumbnail.emptyWorkflow'))}</text>`,
    );
    body.push(pictureBorder(width, height, theme));
    return svgDataUrl(width, height, body.join(''));
  }

  const metaOf = (node: WorkflowNode): NodeMetadata | null => options.objectInfo?.[node.type] ?? node.node_info ?? null;
  const linkedTo = new Map<string, string[]>();
  for (const edge of workflow.edges || []) {
    const inputs = linkedTo.get(edge.to.node);
    if (inputs) inputs.push(edge.to.input); else linkedTo.set(edge.to.node, [edge.to.input]);
  }
  const heights = new Map(nodes.map(node => [node.id, isFrame(node)
    ? node.ui?.height ?? GROUP_DEFAULT_SIZE.height
    : estimateNodeHeight(node, metaOf(node), linkedTo.get(node.id) ?? [])]));
  const estimateOf = (node: WorkflowNode) => heights.get(node.id) ?? NODE_HEADER_H;

  let minX = Infinity;
  let minY = Infinity;
  let maxX = -Infinity;
  let maxY = -Infinity;
  for (const node of nodes) {
    const w = drawnWidth(node);
    const h = estimateOf(node);
    minX = Math.min(minX, node.position[0]);
    minY = Math.min(minY, node.position[1]);
    maxX = Math.max(maxX, node.position[0] + w);
    maxY = Math.max(maxY, node.position[1] + h);
  }
  const pad = 24;
  const bw = maxX - minX + pad * 2;
  const bh = maxY - minY + pad * 2;
  const scale = Math.min(width / bw, height / bh);
  const offX = (width - bw * scale) / 2 + (pad - minX) * scale;
  const offY = (height - bh * scale) / 2 + (pad - minY) * scale;
  const toScreen = (x: number, y: number): [number, number] => [x * scale + offX, y * scale + offY];

  // Frames, behind everything they hold.
  for (const node of nodes) {
    if (!isFrame(node)) continue;
    // As on the canvas: a colour that cannot be read is the default frame colour.
    const color = node.ui?.color && parseColor(node.ui.color) ? node.ui.color : GROUP_DEFAULT_COLOR;
    const [x0, y0] = toScreen(node.position[0], node.position[1]);
    body.push(
      `<rect x="${x0.toFixed(1)}" y="${y0.toFixed(1)}" width="${(drawnWidth(node) * scale).toFixed(1)}" ` +
      `height="${(estimateOf(node) * scale).toFixed(1)}" rx="${Math.max(2, 8 * scale).toFixed(1)}" ` +
      `fill="${esc(color)}" fill-opacity="0.08" stroke="${esc(color)}" stroke-opacity="0.6" stroke-width="1"/>`,
    );
    const title = node.ui?.title;
    if (title) {
      const maxChars = Math.max(6, Math.floor((drawnWidth(node) - 20) * scale / 6));
      const text = title.length > maxChars ? title.slice(0, maxChars - 1) + '…' : title;
      body.push(
        `<text x="${(x0 + 6).toFixed(1)}" y="${(y0 + Math.max(10, 18 * scale)).toFixed(1)}" font-family="Inter, sans-serif" ` +
        `font-weight="600" font-size="${Math.max(9, 12 * scale).toFixed(1)}" fill="${frameTitleColor(color, titleMode)}">${esc(text)}</text>`,
      );
    }
  }

  // Edges (behind nodes).
  const byId = new Map(nodes.map(node => [node.id, node]));
  for (const edge of workflow.edges || []) {
    const a = byId.get(edge.from.node);
    const b = byId.get(edge.to.node);
    if (!a || !b) continue;
    const aW = drawnWidth(a);
    const aH = estimateOf(a);
    const bH = estimateOf(b);
    const [x1, y1] = toScreen(a.position[0] + aW, a.position[1] + aH / 2);
    const [x2, y2] = toScreen(b.position[0], b.position[1] + bH / 2);
    const cd = Math.max(20, Math.hypot(x2 - x1, y2 - y1) * 0.25);
    body.push(
      `<path d="M${x1.toFixed(1)},${y1.toFixed(1)} C${(x1 + cd).toFixed(1)},${y1.toFixed(1)} ` +
      `${(x2 - cd).toFixed(1)},${y2.toFixed(1)} ${x2.toFixed(1)},${y2.toFixed(1)}" ` +
      `fill="none" stroke="${esc(theme.muted)}" stroke-width="1.4"/>`,
    );
  }

  // Nodes.
  for (const node of nodes) {
    if (isFrame(node)) continue;
    const ui = node.ui || {};
    // As on the canvas: a colour that cannot be read falls back to the category's.
    const color = ui.color && parseColor(ui.color) ? ui.color : nodeColor(metaOf(node) ?? { id: node.type });
    if (isReroute(node)) {
      const [cx, cy] = toScreen(node.position[0] + 20, node.position[1] + 10);
      const r = Math.max(3, 6 * scale);
      body.push(`<circle cx="${cx.toFixed(1)}" cy="${cy.toFixed(1)}" r="${r.toFixed(1)}" fill="${esc(color)}"/>`);
      continue;
    }
    const nh = estimateOf(node);
    const [x0, y0] = toScreen(node.position[0], node.position[1]);
    const w = drawnWidth(node) * scale;
    const h = nh * scale;
    const radius = Math.max(2, 8 * scale);
    if (isNote(node)) {
      body.push(
        `<rect x="${x0.toFixed(1)}" y="${y0.toFixed(1)}" width="${w.toFixed(1)}" height="${h.toFixed(1)}" ` +
        `rx="${radius.toFixed(1)}" fill="rgba(245,158,11,0.18)" stroke="#f59e0b" stroke-width="1"/>`,
      );
    } else {
      const headerH = Math.max(6, NODE_HEADER_H * scale);
      body.push(
        `<rect x="${x0.toFixed(1)}" y="${y0.toFixed(1)}" width="${w.toFixed(1)}" height="${h.toFixed(1)}" ` +
        `rx="${radius.toFixed(1)}" fill="${esc(theme.surface)}" stroke="${esc(color)}" stroke-width="1.2"/>`,
        `<path d="M${x0.toFixed(1)},${(y0 + radius).toFixed(1)} q0,${(-radius).toFixed(1)} ${radius.toFixed(1)},${(-radius).toFixed(1)} ` +
        `h${(w - 2 * radius).toFixed(1)} q${radius.toFixed(1)},0 ${radius.toFixed(1)},${radius.toFixed(1)} ` +
        `v${(headerH - radius).toFixed(1)} h${(-w).toFixed(1)} Z" fill="${esc(color)}"/>`,
      );
    }
    // As on the canvas: the node's own title, else its catalogue name, never its type id when there is one.
    const label = ui.title || metaOf(node)?.display_name || node.type || i18n.t('workflowThumbnail.nodeFallback');
    const maxChars = Math.max(6, Math.floor((drawnWidth(node) - 12) * scale / 6));
    const text = label.length > maxChars ? label.slice(0, maxChars - 1) + '…' : label;
    const fontSize = Math.max(9, 11 * scale);
    // As on the canvas: dark on a light header, white on a dark one; a note's
    // title sits on its pale tint over the background, in the theme's text colour.
    const fill = isNote(node) ? esc(theme.text) : textColorOn(color);
    body.push(
      `<text x="${(x0 + 6).toFixed(1)}" y="${(y0 + Math.max(10, NODE_HEADER_H * scale * 0.65)).toFixed(1)}" ` +
      `font-family="Inter, sans-serif" font-weight="600" font-size="${fontSize.toFixed(1)}" fill="${fill}">` +
      `${esc(text)}</text>`,
    );
  }

  body.push(pictureBorder(width, height, theme));

  return svgDataUrl(width, height, body.join(''));
}

/** The subtle border the picture draws round itself, so it needs no frame of its own. */
function pictureBorder(width: number, height: number, theme: ThumbnailTheme): string {
  return `<rect x="0.5" y="0.5" width="${width - 1}" height="${height - 1}" rx="8" ` +
    `fill="none" stroke="${esc(theme.border)}" stroke-width="1"/>`;
}

function svgDataUrl(width: number, height: number, inner: string): string {
  const svg =
    `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}" ` +
    `viewBox="0 0 ${width} ${height}">${inner}</svg>`;
  return `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;
}

/**
 * Rasterise an SVG data URL to a PNG data URL. The canvas here is used purely
 * as an image encoder (it draws a fully-formed SVG image), not as a graph
 * renderer. Needed by the paths that embed the workflow JSON into PNG metadata.
 */
function rasterizeSvgToPng(
  svgDataUrl: string,
  options: { width?: number; height?: number; background?: string; timeoutMs?: number } = {},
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
      resolve(canvas.toDataURL('image/png'));
    };
    img.onerror = () => {
      clearTimeout(timer);
      reject(new Error('Failed to rasterise SVG thumbnail'));
    };
    img.src = svgDataUrl;
  });
}

/**
 * Convenience: render the workflow and rasterise it to a PNG data URL in one
 * step, for callers that need real PNG bytes (export download, template embed).
 */
export async function renderWorkflowThumbnailPng(workflow: Workflow, options: RenderOptions = {}): Promise<string> {
  const svg = renderWorkflowThumbnail(workflow, options);
  const scale = Math.max(0.25, Math.min(1, options.quality ?? 1));
  return rasterizeSvgToPng(svg, {
    width: Math.round((options.width ?? 640) * scale),
    height: Math.round((options.height ?? 400) * scale),
    background: options.transparent ? undefined : (options.background ?? (options.theme ?? DEFAULT_THEME).canvas),
  });
}
