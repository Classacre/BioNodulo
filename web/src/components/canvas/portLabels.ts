// What a node's ports are called, and how the input and the output labels
// share the rows they stand on. Each column keeps as much of the row as it
// needs before either is cut: the rows are a grid of two tracks that grow from
// nothing up to their widest label, so the room is shared out equally and a
// column that has all it needs leaves the rest to the other. Where the row has
// room for it, a column is never narrower than the width that tells its
// labels apart, so two labels of one node are not cut to the same text. A cut
// label is read whole in the canvas tooltip of its port (CanvasTooltip), not
// in a native title. A node is added as wide as its labels need to be read
// whole (contentNodeWidth), up to a limit.
import { useLayoutEffect, type RefObject } from 'react';
import { getSetting, useSetting } from '../../settings/store';
import type { NodeMetadata } from '../../types';
import { getVisibleInputSpecs } from '../../utils/nodeInputVisibility';
import { NODE_WIDTH, isInlineFileValueSpec, isInteractiveWidgetSpec } from '../../utils/nodeLayout';
import { resolveNodeOutputs } from '../../utils/nodeOutputs';
import { paramLabel } from '../../utils/paramLabels';
import { partitionParams } from '../../utils/paramVisibility';
import type { GraphNode } from './canvasModel';
import { labelOnOwnRow } from './paramField';

/** A port row's gutter for its dot (14 px) and the label's padding towards the other column (8 px). */
const PORT_PADDING = 22;
/** The gap between the two columns. */
const COLUMN_GAP = 8;
const ELLIPSIS = '…';

/** A port's label: a subgraph's ports are named after the inner ports they lead to. */
export function portLabel(g: Pick<GraphNode, 'isSubgraph' | 'meta' | 'inputs' | 'outputs'>, name: string, direction: 'in' | 'out'): string {
  if (g.isSubgraph) return (direction === 'in' ? g.inputs : g.outputs).find(port => port.name === name)?.label ?? name;
  return paramLabel(name, direction === 'in' ? g.meta?.input_types?.required?.[name] ?? g.meta?.input_types?.optional?.[name] : null);
}

/**
 * How many characters of each label tell it from every other label of
 * `among` (all of it, for a label another one starts with).
 */
export function distinctChars(labels: readonly string[], among: readonly string[] = labels): number[] {
  return labels.map(label => {
    let shared = 0;
    among.forEach(other => {
      if (other === label) return;
      let common = 0;
      while (common < label.length && common < other.length && label[common] === other[common]) common += 1;
      shared = Math.max(shared, common);
    });
    return Math.min(label.length, shared + 1);
  });
}

/**
 * The least width that shows every label of a column far enough to tell it
 * from the other labels of the node (`among`), a cut one with its ellipsis.
 */
export function distinctWidth(labels: readonly string[], measure: (text: string) => number, among: readonly string[] = labels): number {
  const chars = distinctChars(labels, among);
  return Math.max(0, ...labels.map((label, index) => Math.min(
    measure(label),
    chars[index] >= label.length ? measure(label) : measure(label.slice(0, chars[index]) + ELLIPSIS),
  )));
}

/**
 * The grid columns of the port rows, inputs then outputs, from the width each
 * column needs to tell its labels apart (padding included) and the room of
 * the row. When the row cannot give both theirs, neither keeps one.
 */
export function portColumns(inputsNeed: number, outputsNeed: number, room: number): string {
  if (inputsNeed + outputsNeed + COLUMN_GAP > room) return 'minmax(0, max-content) minmax(0, max-content)';
  return `minmax(${Math.ceil(inputsNeed)}px, max-content) minmax(${Math.ceil(outputsNeed)}px, max-content)`;
}

/** The widest a node is made for its labels when it is added; it can be resized wider by hand. */
export const NODE_MAX_AUTO_WIDTH = 360;
// The node's border (1 px each side).
const NODE_BORDER = 2;
// A parameter row: the body is the node less its border and the 8 px right of
// the controls; the label column takes at most half of it, and the row's
// first 14 px are the gutter of its connection point.
const FIELD_BODY_PAD = 8;
const FIELD_GUTTER = 14;

/**
 * The width a node of `meta` is added at: wide enough for the two port
 * columns (every row shares them) to show their longest labels whole side by
 * side, and for the label column to show the label of every field the node
 * shows; never under NODE_WIDTH, never over NODE_MAX_AUTO_WIDTH, rounded up to
 * 10 px. `measure` gives a text's width in the node's font.
 */
export function contentNodeWidth(
  meta: NodeMetadata,
  params: Record<string, unknown>,
  measure: (text: string) => number,
  density: 'compact' | 'all' = 'compact',
): number {
  const visible = getVisibleInputSpecs(meta, params);
  const inputs = [...Object.entries(visible.required), ...Object.entries(visible.optional)]
    .filter(([key, spec]) => !isInteractiveWidgetSpec(spec) || isInlineFileValueSpec(meta, key, spec))
    .map(([key, spec]) => measure(paramLabel(key, spec)) + PORT_PADDING);
  const outputs = resolveNodeOutputs(meta, params).map(output => measure(paramLabel(output.name)) + PORT_PADDING);
  const both = inputs.length > 0 && outputs.length > 0;
  let need = Math.max(NODE_WIDTH, Math.max(0, ...inputs) + Math.max(0, ...outputs) + (both ? COLUMN_GAP : 0) + NODE_BORDER);
  for (const { key, spec } of partitionParams(meta, params, [], density).shown) {
    if (labelOnOwnRow(key, spec)) continue;
    need = Math.max(need, 2 * (measure(paramLabel(key, spec)) + FIELD_GUTTER) + FIELD_BODY_PAD + NODE_BORDER);
  }
  return Math.min(NODE_MAX_AUTO_WIDTH, Math.ceil(need / 10) * 10);
}

let measuring: OffscreenCanvasRenderingContext2D | null | undefined;

function textMeasure(font: string): ((text: string) => number) | null {
  if (measuring === undefined) {
    measuring = typeof OffscreenCanvas === 'undefined' ? null : new OffscreenCanvas(1, 1).getContext('2d');
  }
  const context = measuring;
  if (!context) return null;
  context.font = font;
  return text => context.measureText(text).width;
}

// A character of the node's font at 12 px is 6.8 px wide on average (see
// utils/nodeLayout.ts); where no canvas can measure, a label is estimated so.
const AVERAGE_CHAR_W = 6.8;

/** A text's width in the font of the labels on a node, at the node text size of the settings. */
export function nodeTextMeasure(): (text: string) => number {
  const size = getSetting('bionodulo.canvas.nodeFontSize');
  const family = typeof document === 'undefined' ? '' : getComputedStyle(document.body).fontFamily;
  return (family && textMeasure(`400 ${size}px ${family}`)) || (text => text.length * AVERAGE_CHAR_W * (size / 12));
}

/**
 * Lays out the port rows of `io` (the .bio-node-io element) for these labels,
 * the node's width and the node text size; a node left without port labels
 * goes back to the stylesheet's columns.
 */
export function usePortColumns(io: RefObject<HTMLElement | null>, inputs: readonly string[], outputs: readonly string[], width: number): void {
  // The labels are measured in the node's font, whose size is a setting.
  const [fontSize] = useSetting('bionodulo.canvas.nodeFontSize');
  const key = JSON.stringify([inputs, outputs, width, fontSize]);
  useLayoutEffect(() => {
    const element = io.current;
    if (!element) return;
    const label = element.querySelector('.bio-node-port-label');
    if (!label) {
      element.style.gridTemplateColumns = '';
      return;
    }
    const style = getComputedStyle(label);
    const measure = textMeasure(`${style.fontStyle} ${style.fontWeight} ${style.fontSize} ${style.fontFamily}`);
    if (!measure) return;
    const [ins, outs] = JSON.parse(key) as [string[], string[]];
    const all = [...ins, ...outs];
    const need = (labels: string[]) => (labels.length ? distinctWidth(labels, measure, all) + PORT_PADDING : 0);
    element.style.gridTemplateColumns = portColumns(need(ins), need(outs), element.clientWidth);
  }, [io, key]);
}
