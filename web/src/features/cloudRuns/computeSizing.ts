// How large the machine of a cloud run should be, for the Compute panel: the
// size its workflow needs, kept to what the plan allows. Where the website names
// its machines (machines.ts) that is the smallest one that covers the need.

import type { ComputeCaps } from '@bionodulo/contract';
import { clampGpuSpec, OFFLINE_RATES, within, type ComputeSpec } from '../../utils/computeSpec';
import { machineFor, type Machine } from './machines';

/** What a CPU size gets at least, where a person can choose any. */
export const MIN_GB_PER_VCPU = 4;

/** The largest size a plan may ask for. */
export type PlanCaps = Pick<ComputeCaps, 'maxVcpu' | 'maxRamGb'>;

const PAID_PLANS = ['starter', 'professional', 'team', 'enterprise'];

/** The limits of a plan while the website has not said them: a paid one takes any size, an unknown one has the limits of the free one. */
export function capsForPlanName(plan: string | null): PlanCaps {
  return PAID_PLANS.includes(plan ?? '') ? { maxVcpu: 1024, maxRamGb: 4096 } : { maxVcpu: 4, maxRamGb: 16 };
}

/** Node slice the recommender needs — WorkflowNode is structurally compatible. */
export interface RecommenderNode {
  id: string;
  type: string;
  params?: Record<string, unknown>;
  inputs?: unknown;
  widgets?: unknown;
}

export interface RecommenderEdge {
  from?: { node?: string } | null;
  to?: { node?: string; input?: string } | null;
  target?: string;
  to_node?: string;
  target_node?: string;
  target_input?: string;
  to_input?: string;
  input?: string;
}

function explicitDoradoCpuMode(node: RecommenderNode, edges: RecommenderEdge[], nested: boolean): boolean {
  if (nested || node.type !== 'dorado_basecaller' || node.params?.device !== 'cpu') return false;
  for (const values of [node.inputs, node.widgets]) {
    if (values !== undefined && (!values || typeof values !== 'object' || Array.isArray(values) || 'device' in values)) return false;
  }
  if (!Array.isArray(edges) || edges.some(edge => !edge || typeof edge !== 'object' || Array.isArray(edge))) return false;
  return !edges.some(edge => {
    const to: unknown = edge.to;
    const destination = to && typeof to === 'object' ? to as { node?: string; input?: string } : {};
    return (edge.target || edge.to_node || edge.target_node || destination.node || (typeof to === 'string' ? to : '')) === node.id &&
      (edge.target_input || edge.to_input || edge.input || destination.input || 'default') === 'device';
  });
}

function workflowNodeRequiresGpu(
  node: RecommenderNode, edges: RecommenderEdge[],
  objectInfo: Record<string, RecommenderMeta | undefined>, nested = false,
): boolean {
  if (objectInfo[node.type]?.requires_gpu && !explicitDoradoCpuMode(node, edges, nested)) return true;
  // Inner port bindings may override a literal, so nested GPU nodes stay conservative.
  if (node.type !== 'subgraph') return false;
  const workflow = node.params?.workflow;
  if (!workflow || typeof workflow !== 'object') return false;
  const raw = (workflow as { nodes?: unknown }).nodes;
  const nodes = Array.isArray(raw) ? raw : raw && typeof raw === 'object' ? Object.values(raw) : [];
  return nodes.some(inner => inner && typeof inner === 'object' &&
    workflowNodeRequiresGpu(inner as RecommenderNode, [], objectInfo, true));
}

/** Minimal objectInfo entry shape the recommender reads. */
interface RecommenderMeta {
  requires_gpu?: boolean;
  input_types?: {
    required?: Record<string, { default?: unknown; min?: number; max?: number }>;
    optional?: Record<string, { default?: unknown; min?: number; max?: number }>;
  };
}

export interface RecommendedSpec {
  vcpu: number;
  ramGb: number;
  /** 0 = CPU-only; 1 = a GPU node is present (the worker is one A10 host). */
  gpuCount: number;
  /** Human-readable basis shown next to the recommendation. */
  basis: string;
}

function nodeThreads(node: RecommenderNode, meta?: RecommenderMeta): number {
  const raw = node.params?.threads;
  if (typeof raw === 'number' && Number.isFinite(raw) && raw >= 1) {
    return Math.min(64, Math.round(raw));
  }
  const spec = meta?.input_types?.required?.threads ?? meta?.input_types?.optional?.threads;
  if (spec) {
    const def = typeof spec.default === 'number' ? spec.default : NaN;
    if (Number.isFinite(def) && def >= 1) return Math.min(64, Math.round(def));
  }
  return 1;
}

/**
 * Recommend a compute size for a workflow graph.
 *
 * vCPU: the engine executes independent nodes concurrently (workers scale to
 * the machine's vCPUs) and threads-bound nodes each claim their `threads`
 * count. The busiest topological "stage" — the level whose summed threads is
 * highest — is therefore the peak demand a right-sized machine should cover.
 * RAM: 4 GB per recommended vCPU (the platform minimum), which covers the
 * common aligner/QC tools that thread-scale their memory. GPU: any node that
 * declares `requires_gpu` routes the run to the A10 worker.
 */
export function recommendComputeSpec(
  nodes: RecommenderNode[],
  edges: RecommenderEdge[],
  objectInfo: Record<string, RecommenderMeta | undefined>,
  { gpu } = OFFLINE_RATES,
): RecommendedSpec {
  if (nodes.length === 0) {
    return { vcpu: 2, ramGb: 8, gpuCount: 0, basis: 'empty workflow' };
  }

  const metaOf = (type: string) => objectInfo[type];
  let gpuCount = 0;
  const threadsById = new Map<string, number>();
  for (const node of nodes) {
    const meta = metaOf(node.type);
    if (workflowNodeRequiresGpu(node, edges, objectInfo)) gpuCount = 1;
    threadsById.set(node.id, nodeThreads(node, meta));
  }

  // Longest-path depth per node; depth groups approximate concurrent stages.
  const parents = new Map<string, string[]>();
  for (const node of nodes) parents.set(node.id, []);
  for (const edge of edges) {
    const from = edge?.from?.node;
    const to = edge?.to?.node;
    if (from && to && parents.has(to) && threadsById.has(from)) {
      parents.get(to)!.push(from);
    }
  }
  const depth = new Map<string, number>();
  const resolveDepth = (id: string, seen: Set<string>): number => {
    if (depth.has(id)) return depth.get(id)!;
    if (seen.has(id)) return 0; // cycle guard — treat as a root
    seen.add(id);
    let d = 0;
    for (const p of parents.get(id) ?? []) {
      d = Math.max(d, resolveDepth(p, seen) + 1);
    }
    seen.delete(id);
    depth.set(id, d);
    return d;
  };
  const stageThreads = new Map<number, number>();
  for (const node of nodes) {
    const d = resolveDepth(node.id, new Set());
    stageThreads.set(d, (stageThreads.get(d) ?? 0) + (threadsById.get(node.id) ?? 1));
  }
  let peak = 0;
  for (const v of stageThreads.values()) peak = Math.max(peak, v);
  peak = Math.max(peak, 2);

  if (gpuCount > 0) {
    const vcpu = within(peak, gpu.minVcpu, gpu.maxVcpu);
    return {
      vcpu,
      ramGb: within(vcpu * MIN_GB_PER_VCPU, gpu.minRamGb, gpu.maxRamGb),
      gpuCount,
      basis: `GPU node in graph · busiest stage ${peak} threads`,
    };
  }
  const vcpu = Math.min(64, peak);
  return {
    vcpu,
    ramGb: Math.max(4, vcpu * MIN_GB_PER_VCPU),
    gpuCount: 0,
    basis: `busiest stage ${peak} threads · ${nodes.length} node${nodes.length === 1 ? '' : 's'}`,
  };
}

/** One-line summary of a recommendation for the panel's auto-size row. */
export function computeAutoNote(rec: RecommendedSpec): string {
  const size = rec.gpuCount > 0
    ? `${rec.vcpu} vCPU / ${rec.ramGb} GB · A10`
    : `${rec.vcpu} vCPU / ${rec.ramGb} GB`;
  return `${size} — ${rec.basis}`;
}

/**
 * Clamp a recommendation into a plan's caps (and GPU bounds when GPU). `machines`
 * are those the plan may use, cheapest first: the run gets the first that covers
 * the need, or the largest when none does.
 */
export function specFromRecommendation(
  rec: RecommendedSpec,
  caps: PlanCaps,
  rates = OFFLINE_RATES,
  machines: readonly Machine[] | null = null,
): ComputeSpec {
  if (rec.gpuCount > 0) {
    return { kind: 'gpu', ...clampGpuSpec(Math.min(caps.maxVcpu, rec.vcpu), Math.min(caps.maxRamGb, rec.ramGb), 1, rates) };
  }
  const machine = machines && (machineFor(rec, machines) ?? machines[machines.length - 1]);
  if (machine) return { kind: 'custom', vcpu: machine.vcpu, ramGb: machine.ramGb };
  const vcpu = Math.min(caps.maxVcpu, Math.max(1, rec.vcpu));
  const ramGb = Math.min(caps.maxRamGb, Math.max(vcpu * MIN_GB_PER_VCPU, rec.ramGb));
  return { kind: 'custom', vcpu, ramGb };
}
