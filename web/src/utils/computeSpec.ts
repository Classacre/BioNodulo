// The size of a cloud run's machine, what it costs and how it is asked for. The
// website prices and checks every run again when it is submitted. Its rates,
// machines and limits come with its answer to POST /api/billing/estimate
// (features/cloudRuns/computeRates.ts). This file loads with the editor: what
// only the Compute panel needs is in features/cloudRuns/computeSizing.ts.

import type { ComputeRates, RunCompute } from '@bionodulo/contract';

/**
 * The website's rates (credits per second; 1 credit = $0.01) and GPU limits as
 * they were when this editor was built: for when it cannot be asked.
 */
export const OFFLINE_RATES: ComputeRates = {
  creditPerVcpuSecond: 0.00127,
  creditPerGbSecond: 0.000195,
  gpu: { creditPerSecondPerGpu: 0.025, minVcpu: 4, maxVcpu: 64, minRamGb: 16, maxRamGb: 256, maxGpuCount: 4 },
};

/** The size of a GPU worker nobody resized: a request without a size gets it. */
export const GPU_BASE_VCPU = 4;
export const GPU_BASE_RAM_GB = 16;

/** Whole, and within the bounds. */
export const within = (value: number, min: number, max: number) => Math.min(max, Math.max(min, Math.round(value)));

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
