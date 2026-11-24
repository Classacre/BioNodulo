// What a node's ports are called, and how the input and the output labels
// share the rows they stand on. Each column keeps as much of the row as it
// needs before either is cut: the rows are a grid of two tracks that grow from
// nothing up to their widest label, so the room is shared out equally and a
// column that has all it needs leaves the rest to the other. Where the row has
// room for it, a column is never narrower than the width that tells its
// labels apart, so two labels of one node are not cut to the same text. A cut
// label is read whole in the canvas tooltip of its port (CanvasTooltip), not
// in a native title.
import { useLayoutEffect, type RefObject } from 'react';
import { paramLabel } from '../../utils/paramLabels';
import type { GraphNode } from './canvasModel';

/** A port row's gutter for its dot (14 px) and the label's padding towards the other column (8 px). */
const PORT_PADDING = 22;
/** The gap between the two columns. */
const COLUMN_GAP = 8;
const ELLIPSIS = '…';

/** A port's label: a subgraph's ports keep the names of the inner ports they lead to. */
export function portLabel(g: Pick<GraphNode, 'isSubgraph' | 'meta'>, name: string, direction: 'in' | 'out'): string {
  if (g.isSubgraph) return name;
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

/** Lays out the port rows of `io` (the .bio-node-io element) for these labels and node width. */
export function usePortColumns(io: RefObject<HTMLElement | null>, inputs: readonly string[], outputs: readonly string[], width: number): void {
  const key = JSON.stringify([inputs, outputs, width]);
  useLayoutEffect(() => {
    const element = io.current;
    const label = element?.querySelector('.bio-node-port-label');
    if (!element || !label) return;
    const style = getComputedStyle(label);
    const measure = textMeasure(`${style.fontStyle} ${style.fontWeight} ${style.fontSize} ${style.fontFamily}`);
    if (!measure) return;
    const [ins, outs] = JSON.parse(key) as [string[], string[]];
    const all = [...ins, ...outs];
    const need = (labels: string[]) => (labels.length ? distinctWidth(labels, measure, all) + PORT_PADDING : 0);
    element.style.gridTemplateColumns = portColumns(need(ins), need(outs), element.clientWidth);
  }, [io, key]);
}
