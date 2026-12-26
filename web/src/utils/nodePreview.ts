// Inline node output previews — pure helpers.
//
// RunRecord.previews maps nodeId -> file path for nodes that produced a
// previewable artifact; a step inside a subgraph stands there behind the
// subgraph's id ("sub/plot") and so never on a canvas node. The canvas renders that preview inside
// the node body: images render inline, delimited tables render as a mini-table,
// everything else shows a chip that opens the existing HTML preview modal.

import type { RunRecord } from '../types';
import { appPath } from './appBase';

export type NodePreviewKind = 'image' | 'table' | 'other';

const IMAGE_EXTENSIONS = new Set(['png', 'jpg', 'jpeg', 'gif', 'svg', 'webp']);
const TABLE_EXTENSIONS = new Set(['tsv', 'csv', 'tab']);

export function previewKindForPath(path: string): NodePreviewKind {
  const clean = path.split(/[?#]/)[0];
  const dot = clean.lastIndexOf('.');
  if (dot < 0) return 'other';
  const ext = clean.slice(dot + 1).toLowerCase();
  if (IMAGE_EXTENSIONS.has(ext)) return 'image';
  if (TABLE_EXTENSIONS.has(ext)) return 'table';
  return 'other';
}

export interface NodePreviewRef {
  runId: string;
  nodeId: string;
  path: string;
  /** How often the step took its preview back in this run, once it did. */
  retry?: number;
}

/**
 * Where the engine serves a preview, by the step's own id. A step that is tried again writes its
 * plot to the same path, and the browser keeps showing what it has once read
 * from an address: the address of each attempt is another one.
 */
export function previewUrl({ runId, nodeId, path, retry }: NodePreviewRef): string {
  return appPath(`/api/previews/${runId}/${nodeId.split('/').pop()}?path=${encodeURIComponent(path)}${retry ? `&retry=${retry}` : ''}`);
}

/** Whether two previews are the same file of the same attempt. */
export function samePreview(a: NodePreviewRef | undefined, b: NodePreviewRef | undefined): boolean {
  return a === b || (!!a && !!b
    && a.runId === b.runId && a.nodeId === b.nodeId && a.path === b.path && a.retry === b.retry);
}

function runTime(run: RunRecord): number {
  const stamp = run.end_time || run.start_time || '';
  const parsed = Date.parse(stamp);
  return Number.isNaN(parsed) ? 0 : parsed;
}

/**
 * The preview to show for each node comes only from that node's latest run (by
 * end/start time). A newer running or failed attempt suppresses an older
 * preview: showing prior output as though the current attempt produced it is
 * misleading, especially for validation/evidence nodes.
 */
export function deriveLatestPreviews(runs: RunRecord[]): Record<string, NodePreviewRef> {
  const sorted = [...runs].sort((a, b) => runTime(b) - runTime(a));
  const out: Record<string, NodePreviewRef> = {};
  const seen = new Set<string>();
  for (const run of sorted) {
    const previews = run.previews || {};
    const participatingNodes = new Set([
      ...(run.execution_plan || []),
      ...(run.node_statuses || []).map(status => status.node_id),
      ...Object.keys(previews),
    ]);
    for (const nodeId of participatingNodes) {
      if (seen.has(nodeId)) continue;
      seen.add(nodeId);
      const path = previews[nodeId];
      const retry = run.preview_retries?.[nodeId];
      if (path) out[nodeId] = { runId: run.run_id, nodeId, path, ...(retry && { retry }) };
    }
  }
  return out;
}

export interface TablePreviewData {
  header: string[];
  rows: string[][];
  /** Total data rows in the file (excluding the header). */
  totalRows: number;
  truncated: boolean;
}

/**
 * Parse the first `maxRows` data rows of a tsv/csv file. Delimiter is inferred
 * from the header line (tab wins over comma). Intentionally simple — no quoted
 * field support; run artifacts are engine-written and flat.
 */
export function parseDelimitedPreview(text: string, maxRows = 5): TablePreviewData {
  const lines = text.split(/\r?\n/).filter(line => line.trim().length > 0);
  if (lines.length === 0) return { header: [], rows: [], totalRows: 0, truncated: false };
  const delimiter = lines[0].includes('\t') ? '\t' : ',';
  const header = lines[0].split(delimiter).map(cell => cell.trim());
  const dataLines = lines.slice(1);
  const rows = dataLines.slice(0, maxRows).map(line => line.split(delimiter).map(cell => cell.trim()));
  return {
    header,
    rows,
    totalRows: dataLines.length,
    truncated: dataLines.length > rows.length,
  };
}
