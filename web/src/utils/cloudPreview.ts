import i18n from '../i18n';
import type { RunOutput } from '@bionodulo/contract';
import type { RunRecord, Workflow } from '../types';

export const CLOUD_PREVIEW_MAX_BYTES = 2 * 1024 * 1024;
export type CloudPreviewOutput = Omit<RunOutput, 'url'>;
export type CloudPreviewKind = 'image' | 'html' | 'text';

export function parseCloudPreviewGraph(value: unknown): RunRecord['cloud_preview_graph'] | undefined {
  if (!value || typeof value !== 'object') return undefined;
  const graph = value as Record<string, unknown>;
  if (!Array.isArray(graph.nodes) || !Array.isArray(graph.edges) || graph.nodes.length > 2000 || graph.edges.length > 5000) return undefined;
  const nodes: NonNullable<RunRecord['cloud_preview_graph']>['nodes'] = [];
  const ids = new Set<string>();
  for (const raw of graph.nodes) {
    if (!raw || typeof raw !== 'object') return undefined;
    const node = raw as Record<string, unknown>;
    if (typeof node.id !== 'string' || !node.id || typeof node.type !== 'string' || !node.type || ids.has(node.id)) return undefined;
    ids.add(node.id); nodes.push({ id: node.id, type: node.type });
  }
  const edges: NonNullable<RunRecord['cloud_preview_graph']>['edges'] = [];
  for (const raw of graph.edges) {
    if (!raw || typeof raw !== 'object') return undefined;
    const edge = raw as { id?: unknown; from?: { node?: unknown; output?: unknown }; to?: { node?: unknown; input?: unknown } };
    if (!edge.from || !edge.to || typeof edge.from.node !== 'string' || typeof edge.from.output !== 'string'
      || typeof edge.to.node !== 'string' || typeof edge.to.input !== 'string' || !ids.has(edge.from.node) || !ids.has(edge.to.node)) return undefined;
    edges.push({ id: typeof edge.id === 'string' ? edge.id : `edge-${edges.length}`, from: { node: edge.from.node, output: edge.from.output }, to: { node: edge.to.node, input: edge.to.input } });
  }
  return { nodes, edges };
}

export function latestCloudRunForWorkflow(runs: RunRecord[], workflowId?: string): RunRecord | undefined {
  const time = (run: RunRecord) => Date.parse(run.start_time || run.end_time || '') || 0;
  return workflowId ? runs.filter(run => run.options?.cloud === true && run.workflow_id === workflowId).sort((a, b) => time(b) - time(a))[0] : undefined;
}

/** Recognize both the worker's automatic ROCrate and an explicit ROCrate node. */
export function cloudExecutedGraphOutput(outputs: RunOutput[], teamId: string, runId: string, observedNodeIds: Iterable<string>): RunOutput | undefined {
  const prefix = `${teamId}/${runId}/`;
  const observed = new Set(observedNodeIds);
  return outputs.find(output => output.name === 'bionodulo-workflow.json' && output.size <= CLOUD_PREVIEW_MAX_BYTES
    && output.key === `${prefix}ro-crate/workflow/bionodulo-workflow.json`)
    || outputs.find(output => {
      if (output.name !== 'bionodulo-workflow.json' || output.size > CLOUD_PREVIEW_MAX_BYTES || !output.key.startsWith(prefix)) return false;
      const path = output.key.slice(prefix.length).split('/');
      return path.length === 3 && observed.has(path[0]) && path[1] === 'ro_crate' && path[2] === 'bionodulo-workflow.json';
    });
}

export function cloudPreviewKind(output: Pick<RunOutput, 'name'>): CloudPreviewKind | null {
  const ext = output.name.split('.').pop()?.toLowerCase();
  if (['png', 'jpg', 'jpeg', 'gif', 'webp', 'svg'].includes(ext || '')) return 'image';
  if (['html', 'htm'].includes(ext || '')) return 'html';
  if (['csv', 'tsv', 'txt', 'json', 'md'].includes(ext || '')) return 'text';
  return null;
}

export function withoutCloudDownloadUrl(output: RunOutput): CloudPreviewOutput {
  const { url: _url, ...metadata } = output;
  return metadata;
}

/** Only exact committed run/node prefixes may associate an artifact with a node. */
export function cloudOutputNodeId(output: CloudPreviewOutput, teamId: string, runId: string): string | null {
  const prefix = `${teamId}/${runId}/`;
  if (!output.key.startsWith(prefix)) return null;
  const parts = output.key.slice(prefix.length).split('/');
  if (parts.length < 2 || parts.some(part => !part || part === '.' || part === '..')) return null;
  return parts[0];
}

/**
 * Evidence belongs to the latest attempt of this workflow. A newer incomplete
 * or failed attempt suppresses every older cloud preview, even for legacy runs
 * whose complete execution plan is unknown. Without `teamId` (the desktop app,
 * which lists only runs started there) the team is the one the run's results are stored for.
 */
export function deriveCloudNodeOutputs(runs: RunRecord[], workflow: Workflow, teamId?: string): Record<string, { runId: string; outputs: CloudPreviewOutput[] }> {
  if (!workflow.id) return {};
  const run = latestCloudRunForWorkflow(runs, workflow.id);
  if (!run || run.status !== 'completed') return {};
  const team = teamId ?? run.cloud_outputs?.[0]?.key.split('/')[0];
  if (!team) return {};
  const observed = new Set([...run.execution_plan, ...run.node_statuses.map(node => node.node_id)]);
  const failedNodes = new Set(run.node_statuses.filter(node => node.status === 'error' || node.status === 'skipped').map(node => node.node_id));
  const byNode = new Map<string, CloudPreviewOutput[]>();
  for (const raw of run.cloud_outputs || []) {
    const output = withoutCloudDownloadUrl(raw);
    const nodeId = cloudOutputNodeId(output, team, run.run_id);
    if (!nodeId || !observed.has(nodeId) || failedNodes.has(nodeId)) continue;
    // Generated head summaries are useful in history, but do not replace the
    // actual plot/report of a node on the canvas.
    if (output.key.includes('/_head_preview/')) continue;
    byNode.set(nodeId, [...(byNode.get(nodeId) || []), output]);
  }
  const result: Record<string, { runId: string; outputs: CloudPreviewOutput[] }> = {};
  for (const node of workflow.nodes) {
    if (!observed.has(node.id) || failedNodes.has(node.id)) continue;
    const executedNode = run.cloud_preview_graph?.nodes.find(candidate => candidate.id === node.id);
    if (run.cloud_preview_graph && executedNode?.type !== node.type) continue;
    let outputs = byNode.get(node.id) || [];
    const wanted = node.type === 'image_preview' ? 'image' : node.type === 'html_preview' ? 'html' : null;
    if (wanted && !outputs.some(output => cloudPreviewKind(output) === wanted) && run.cloud_preview_graph) {
      const incoming = run.cloud_preview_graph.edges.filter(edge => edge.to.node === node.id && edge.to.input === 'file');
      if (incoming.length === 1 && observed.has(incoming[0].from.node)) {
        // The immutable output manifest lacks output-port metadata. Present all
        // compatible artifacts from the exact upstream node for explicit choice,
        // rather than guessing a port from a filename or choosing the first one.
        outputs = [...(byNode.get(incoming[0].from.node) || []).filter(output => cloudPreviewKind(output) === wanted), ...outputs];
      }
    }
    if (outputs.length) result[node.id] = { runId: run.run_id, outputs };
  }
  return result;
}

/** Blob/srcdoc responses cannot inherit HTTP CSP headers. Deny all networking. */
export function sandboxedCloudHtml(html: string): string {
  return `<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data: blob:; style-src 'unsafe-inline'; font-src data:; base-uri 'none'; form-action 'none'">${html}`;
}

/** Inspect inert template contents only; never attach report markup to the app.
 * This is a presentation fallback, not a sanitizer or permission to run scripts.
 */
export function cloudHtmlPreviewFallback(html: string): string | null {
  if (html.length > CLOUD_PREVIEW_MAX_BYTES) return i18n.t('cloudPreview.reportTooLarge');
  const template = document.createElement('template');
  template.innerHTML = html;
  const content = template.content;
  const scripts = Array.from(content.querySelectorAll('script')).filter(script => {
    const type = script.getAttribute('type')?.trim().toLowerCase() || '';
    return !type || type === 'module' || /(?:java|ecma)script/.test(type);
  });
  const plotly = Boolean(content.querySelector('.plotly-graph-div'))
    || scripts.some(script => /plotly/i.test(script.getAttribute('src') || '') || /\bPlotly\.(?:newPlot|react|plot)\s*\(/.test(script.textContent || ''));
  content.querySelectorAll('script,style,link,meta,title,template,[hidden],[aria-hidden="true"]').forEach(element => element.remove());
  const staticGraphic = Boolean(content.querySelector('svg > :not(title):not(desc):not(metadata), img[src^="data:"], img[src^="blob:"]'));
  if (plotly && !staticGraphic) return i18n.t('cloudPreview.reportNeedsScripts');
  if (scripts.length && !content.textContent?.trim() && !staticGraphic) return i18n.t('cloudPreview.reportNoStaticContent');
  return null;
}
