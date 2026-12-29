// What a cloud run's machine costs and how large it may be, for the editor's
// Compute panel: slider bounds, a live credits/hour quote and a size
// recommended for the workflow. The website prices and checks every run again
// when it is submitted. Its rates and limits come with its answer to POST
// /api/billing/estimate (features/cloudRuns/computeRates.ts).

import type { ComputeCaps, ComputeRates, RunCompute } from '@bionodulo/contract';

/**
 * The website's rates (credits per second; 1 credit = $0.01) and GPU limits as
 * they were when this editor was built: for when it cannot be asked.
 */
export const OFFLINE_RATES: ComputeRates = {
  creditPerVcpuSecond: 0.00127,
  creditPerGbSecond: 0.000195,
  gpu: { creditPerSecondPerGpu: 0.025, minVcpu: 4, maxVcpu: 64, minRamGb: 16, maxRamGb: 256, maxGpuCount: 4 },
};
export const MIN_GB_PER_VCPU = 4;

/** The size of a GPU worker nobody resized: a request without a size gets it. */
export const GPU_BASE_VCPU = 4;
export const GPU_BASE_RAM_GB = 16;

const within = (value: number, min: number, max: number) => Math.min(max, Math.max(min, Math.round(value)));

/** Credits/second for a GPU worker: the accelerators plus the machine around them. */
export function gpuComputeRate(vcpu: number, ramGb: number, gpuCount = 1, rates = OFFLINE_RATES): number {
  return within(gpuCount, 1, rates.gpu.maxGpuCount) * rates.gpu.creditPerSecondPerGpu + customComputeRate(vcpu, ramGb, rates);
}

/** Credits/second for an arbitrary spec (max of CPU- and RAM-derived). */
export function customComputeRate(vcpu: number, ramGb: number, rates = OFFLINE_RATES): number {
  return Math.max(
    Math.max(0, vcpu) * rates.creditPerVcpuSecond,
    Math.max(0, ramGb) * rates.creditPerGbSecond,
  );
}

/** A run's compute size: a CPU machine, or a GPU worker with its A10 count. */
export type ComputeSpec =
  | { kind: 'gpu'; vcpu: number; ramGb: number; gpuCount?: number }
  | { kind: 'custom'; vcpu: number; ramGb: number };

/** vCPU and GB RAM the website runs each retired preset name as. */
const RETIRED_PRESETS = new Map<unknown, readonly [number, number]>([
  ['micro', [1, 4]], ['small', [2, 16]], ['medium', [8, 64]], ['large', [16, 128]], ['xlarge', [32, 256]], ['extreme', [64, 1024]],
]);

/** The size an earlier session stored, or null when it is none; an older editor stored a preset by its name. */
export function storedComputeSpec(value: unknown): ComputeSpec | null {
  const stored = value as Partial<Record<'kind' | 'profile' | 'vcpu' | 'ramGb', unknown>> | null;
  if (stored?.kind === 'custom' || stored?.kind === 'gpu') {
    return Number.isFinite(stored.vcpu) && Number.isFinite(stored.ramGb) ? stored as ComputeSpec : null;
  }
  if (stored?.kind !== 'profile') return null;
  if (stored.profile === 'gpu') return { kind: 'gpu', vcpu: GPU_BASE_VCPU, ramGb: GPU_BASE_RAM_GB };
  const size = RETIRED_PRESETS.get(stored.profile);
  return size ? { kind: 'custom', vcpu: size[0], ramGb: size[1] } : null;
}

/** GPU count of a spec (0 for CPU-only). */
export function specGpuCount(spec: ComputeSpec, rates = OFFLINE_RATES): number {
  return spec.kind === 'gpu' ? within(spec.gpuCount ?? 1, 1, rates.gpu.maxGpuCount) : 0;
}

/** Clamp a GPU selection into the server's GPU bounds. */
export function clampGpuSpec(
  vcpu: number,
  ramGb: number,
  gpuCount = 1,
  { gpu } = OFFLINE_RATES,
): { vcpu: number; ramGb: number; gpuCount: number } {
  return {
    vcpu: within(vcpu, gpu.minVcpu, gpu.maxVcpu),
    ramGb: within(ramGb, gpu.minRamGb, gpu.maxRamGb),
    gpuCount: within(gpuCount, 1, gpu.maxGpuCount),
  };
}

export function specCreditsPerHour(spec: ComputeSpec, rates = OFFLINE_RATES): number {
  const { vcpu, ramGb } = spec;
  return Math.round((spec.kind === 'gpu'
    ? gpuComputeRate(vcpu, ramGb, spec.gpuCount, rates)
    : customComputeRate(vcpu, ramGb, rates)) * 3600);
}

export function specLabel(spec: ComputeSpec, rates = OFFLINE_RATES): string {
  const size = `${spec.vcpu} vCPU / ${spec.ramGb} GB`;
  if (spec.kind !== 'gpu') return size;
  const gpus = specGpuCount(spec, rates);
  return `${size} · ${gpus > 1 ? `A10 ×${gpus}` : 'A10'} (auto-matched)`;
}

/** The largest machine a plan may ask for. */
export type PlanCaps = Omit<ComputeCaps, 'allowedProfiles'>;

/**
 * Per-plan max RAM (GB), mirroring the server. 0 = unlimited (paid plans let the
 * user choose any size). Free is the only capped tier.
 */
export const PLAN_MAX_RAM_GB: Record<string, number> = {
  free: 16,
  starter: 0,
  professional: 0,
  team: 0,
  enterprise: 0,
};

/** Per-plan caps (mirror of the server computeCapsForPlan). */
export function computeCapsForPlan(plan: string | null, maxRamGb: number): PlanCaps {
  if (!plan || plan === 'free') {
    return { maxRamGb: 16, maxVcpu: 4, allowsCustom: true };
  }
  const cap = maxRamGb > 0 ? maxRamGb : 4096;
  return {
    maxRamGb: cap,
    maxVcpu: Math.max(1, Math.floor(cap / MIN_GB_PER_VCPU)),
    allowsCustom: true,
  };
}

/** Caps for a plan name, looking up its RAM limit from PLAN_MAX_RAM_GB. */
export function capsForPlanName(plan: string | null): PlanCaps {
  return computeCapsForPlan(plan, PLAN_MAX_RAM_GB[plan ?? 'free'] ?? 16);
}

/** Whether a size is within a plan's caps. */
export function sizeAllowed(caps: PlanCaps, vcpu: number, ramGb: number): boolean {
  return vcpu <= caps.maxVcpu && ramGb <= caps.maxRamGb;
}

/**
 * Serialize a ComputeSpec into the /api/runs request shape. CPU sizes go as a
 * custom {vcpu, ramGb}; GPU workers go as `resourceProfile: 'gpu'` (the
 * accelerator cannot be expressed as CPU/RAM) with gpuCount and the worker's
 * customVcpu/customMemoryGb when it differs from the base.
 */
export function specToRunBody(spec: ComputeSpec, rates = OFFLINE_RATES): RunCompute {
  if (spec.kind === 'custom') return { compute: { vcpu: spec.vcpu, ramGb: spec.ramGb } };
  const { vcpu, ramGb, gpuCount } = clampGpuSpec(spec.vcpu, spec.ramGb, spec.gpuCount, rates);
  const body: RunCompute = { resourceProfile: 'gpu' };
  // The GPU BASE dims need no override; anything else sizes the worker.
  if (vcpu !== GPU_BASE_VCPU || ramGb !== GPU_BASE_RAM_GB) {
    body.customVcpu = vcpu;
    body.customMemoryGb = ramGb;
  }
  if (gpuCount > 1) body.gpuCount = gpuCount;
  return body;
}

// ---------------------------------------------------------------------------
// Workflow auto-sizing
// ---------------------------------------------------------------------------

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

/** Clamp a recommendation into a plan's caps (and GPU bounds when GPU). */
export function specFromRecommendation(
  rec: RecommendedSpec,
  caps: Pick<PlanCaps, 'maxVcpu' | 'maxRamGb'>,
  rates = OFFLINE_RATES,
): ComputeSpec {
  if (rec.gpuCount > 0) {
    return { kind: 'gpu', ...clampGpuSpec(Math.min(caps.maxVcpu, rec.vcpu), Math.min(caps.maxRamGb, rec.ramGb), 1, rates) };
  }
  const vcpu = Math.min(caps.maxVcpu, Math.max(1, rec.vcpu));
  const ramGb = Math.min(caps.maxRamGb, Math.max(vcpu * MIN_GB_PER_VCPU, rec.ramGb));
  return { kind: 'custom', vcpu, ramGb };
}
