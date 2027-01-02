import { describe, it, expect } from 'vitest';
import {
  customComputeRate,
  gpuComputeRate,
  specCreditsPerHour,
  specLabel,
  specGpuCount,
  clampGpuSpec,
  specToRunBody,
  GPU_BASE_RAM_GB,
  GPU_BASE_VCPU,
  OFFLINE_RATES,
  storedComputeSpec,
} from '../utils/computeSpec';
import { capsForPlanName, recommendComputeSpec, specFromRecommendation } from '../features/cloudRuns/computeSizing';

describe('customComputeRate (mirror of server sell-rates)', () => {
  it('8 vCPU / 64 GB is RAM-bound', () => {
    // Repriced 2026-08-01: 64 * 0.000195 = 0.01248 now exceeds 8 * 0.00127,
    // so this shape flipped from vCPU-bound to RAM-bound.
    expect(customComputeRate(8, 64)).toBeCloseTo(0.01248, 6);
  });
  it('4 vCPU / 128 GB is RAM-bound', () => {
    expect(customComputeRate(4, 128)).toBeCloseTo(0.02496, 7);
  });
});

describe('specCreditsPerHour / specLabel', () => {
  it('custom hourly cost + label', () => {
    // 12 vCPU / 96 GB → max(12*0.00127, 96*0.000195)=0.01872 → 67 cr/hr
    expect(specCreditsPerHour({ kind: 'custom', vcpu: 12, ramGb: 96 })).toBe(67);
    expect(specLabel({ kind: 'custom', vcpu: 12, ramGb: 96 })).toBe('12 vCPU / 96 GB');
  });
});

describe('capsForPlanName (while the website has not said the limits)', () => {
  it('caps free, no plan and a name it does not know at 4 vCPU / 16 GB', () => {
    for (const plan of ['free', null, 'made up']) expect(capsForPlanName(plan)).toEqual({ maxVcpu: 4, maxRamGb: 16 });
  });
  it('takes any size on a paid plan', () => {
    for (const plan of ['starter', 'professional', 'team', 'enterprise']) {
      expect(capsForPlanName(plan)).toEqual({ maxVcpu: 1024, maxRamGb: 4096 });
    }
  });
});

describe('specToRunBody (sliders-only spec)', () => {
  it('serializes CPU sizes to a custom compute body', () => {
    expect(specToRunBody({ kind: 'custom', vcpu: 8, ramGb: 64 })).toEqual({ compute: { vcpu: 8, ramGb: 64 } });
  });
  it('serializes the GPU preset as a named resourceProfile', () => {
    // An accelerator cannot be expressed as {vcpu,ramGb}; the GPU worker must
    // submit by name so the server provisions (and bills) the A10.
    expect(specToRunBody({ kind: 'gpu', vcpu: 4, ramGb: 16 })).toEqual({ resourceProfile: 'gpu' });
  });
  it('serializes a CUSTOM GPU size as resourceProfile + customVcpu/customMemoryGb', () => {
    expect(specToRunBody({ kind: 'gpu', vcpu: 12, ramGb: 64 })).toEqual({
      resourceProfile: 'gpu',
      customVcpu: 12,
      customMemoryGb: 64,
    });
  });
  it('emits gpuCount only above the 1-GPU base', () => {
    expect(specToRunBody({ kind: 'gpu', vcpu: 8, ramGb: 32, gpuCount: 1 })).toEqual({
      resourceProfile: 'gpu',
      customVcpu: 8,
      customMemoryGb: 32,
    });
    expect(specToRunBody({ kind: 'gpu', vcpu: 8, ramGb: 32, gpuCount: 3 })).toEqual({
      resourceProfile: 'gpu',
      customVcpu: 8,
      customMemoryGb: 32,
      gpuCount: 3,
    });
    expect(specToRunBody({ kind: 'gpu', vcpu: GPU_BASE_VCPU, ramGb: GPU_BASE_RAM_GB, gpuCount: 2 })).toEqual({
      resourceProfile: 'gpu',
      gpuCount: 2,
    });
  });
  it('serializes the GPU base dims without overrides (base = preset)', () => {
    expect(specToRunBody({ kind: 'gpu', vcpu: GPU_BASE_VCPU, ramGb: GPU_BASE_RAM_GB }))
      .toEqual({ resourceProfile: 'gpu' });
  });
  it('clamps an out-of-bounds GPU selection into the serialize bounds', () => {
    // 2/8 clamps up to the 4/16 base — which serializes as the plain preset.
    expect(specToRunBody({ kind: 'gpu', vcpu: 2, ramGb: 8 })).toEqual({
      resourceProfile: 'gpu',
    });
    // Above-bounds values clamp to the 64/256 ceiling and DO carry overrides.
    expect(specToRunBody({ kind: 'gpu', vcpu: 999, ramGb: 999 })).toEqual({
      resourceProfile: 'gpu',
      customVcpu: 64,
      customMemoryGb: 256,
    });
  });
});

describe('GPU worker (customizable A10 base + count)', () => {
  it('is accelerator-priced: A10 base + the CPU/RAM formula', () => {
    // 4/16: 0.025 (A10) + max(4*0.00127, 16*0.000195)=0.00508 -> 108 cr/hr.
    expect(gpuComputeRate(4, 16)).toBeCloseTo(0.03008, 6);
    expect(specCreditsPerHour({ kind: 'gpu', vcpu: 4, ramGb: 16 })).toBe(108);
  });
  it('prices custom GPU dims and the multi-GPU tier', () => {
    // 16 vCPU / 64 GB: 0.025 + max(16*0.00127, 64*0.000195)=0.02032
    expect(gpuComputeRate(16, 64)).toBeCloseTo(0.04532, 6);
    // 2 GPUs: 2 * A10 + the same CPU/RAM portion
    expect(gpuComputeRate(16, 64, 2)).toBeCloseTo(0.025 * 2 + 0.02032, 6);
    expect(specCreditsPerHour({ kind: 'gpu', vcpu: 16, ramGb: 64, gpuCount: 2 }))
      .toBe(Math.round((0.025 * 2 + 0.02032) * 3600));
  });
  it('labels the GPU as A10 (auto-matched), with ×N for multi-GPU', () => {
    expect(specLabel({ kind: 'gpu', vcpu: 16, ramGb: 64 })).toBe('16 vCPU / 64 GB · A10 (auto-matched)');
    expect(specLabel({ kind: 'gpu', vcpu: 16, ramGb: 64, gpuCount: 4 })).toBe('16 vCPU / 64 GB · A10 ×4 (auto-matched)');
  });
  it('specGpuCount: 0 for CPU specs, clamped count for GPU specs', () => {
    expect(specGpuCount({ kind: 'custom', vcpu: 8, ramGb: 32 })).toBe(0);
    expect(specGpuCount({ kind: 'gpu', vcpu: 8, ramGb: 32 })).toBe(1);
    expect(specGpuCount({ kind: 'gpu', vcpu: 8, ramGb: 32, gpuCount: 2 })).toBe(2);
    expect(specGpuCount({ kind: 'gpu', vcpu: 8, ramGb: 32, gpuCount: 99 })).toBe(OFFLINE_RATES.gpu.maxGpuCount);
  });
  it('clamps GPU selections into the 4-64 vCPU / 16-256 GB / 1-4 GPU bounds', () => {
    expect(clampGpuSpec(2, 8)).toEqual({ vcpu: 4, ramGb: 16, gpuCount: 1 });
    expect(clampGpuSpec(999, 999, 9)).toEqual({ vcpu: 64, ramGb: 256, gpuCount: 4 });
  });
});

describe('a size stored by an earlier session', () => {
  it('keeps a machine as it is', () => {
    expect(storedComputeSpec({ kind: 'custom', vcpu: 12, ramGb: 96 })).toEqual({ kind: 'custom', vcpu: 12, ramGb: 96 });
    expect(storedComputeSpec({ kind: 'gpu', vcpu: 8, ramGb: 32, gpuCount: 2 })).toEqual({ kind: 'gpu', vcpu: 8, ramGb: 32, gpuCount: 2 });
  });
  it('reads a preset name as the size the website runs it as', () => {
    expect(storedComputeSpec({ kind: 'profile', profile: 'medium' })).toEqual({ kind: 'custom', vcpu: 8, ramGb: 64 });
    expect(storedComputeSpec({ kind: 'profile', profile: 'extreme' })).toEqual({ kind: 'custom', vcpu: 64, ramGb: 1024 });
    expect(storedComputeSpec({ kind: 'profile', profile: 'gpu' })).toEqual({ kind: 'gpu', vcpu: GPU_BASE_VCPU, ramGb: GPU_BASE_RAM_GB });
  });
  it('reads nothing from anything else', () => {
    for (const value of [null, 7, 'small', {}, { kind: 'profile', profile: 'huge' }, { kind: 'custom' }, { kind: 'gpu', vcpu: '8', ramGb: 32 }]) {
      expect(storedComputeSpec(value)).toBeNull();
    }
  });
});

describe('recommendComputeSpec (workflow auto-sizing)', () => {
  const edges = (pairs: Array<[string, string]>) =>
    pairs.map(([from, to]) => ({ from: { node: from }, to: { node: to } }));

  it('empty workflow recommends a small CPU size', () => {
    const rec = recommendComputeSpec([], [], {});
    expect(rec.gpuCount).toBe(0);
    expect(rec.vcpu).toBe(2);
  });

  it('sizes vCPU to the busiest concurrent stage, not the node count', () => {
    // Chain of 3 nodes × 8 threads: stages are sequential → peak 8.
    const nodes = [
      { id: 'a', type: 'align', params: { threads: 8 } },
      { id: 'b', type: 'sort', params: { threads: 8 } },
      { id: 'c', type: 'call', params: { threads: 8 } },
    ];
    const rec = recommendComputeSpec(nodes, edges([['a', 'b'], ['b', 'c']]), {});
    expect(rec.vcpu).toBe(8);
    expect(rec.ramGb).toBe(32);
    expect(rec.gpuCount).toBe(0);
  });

  it('sums parallel branches: 3 × 4-thread forks at one stage → 12 vCPU', () => {
    const nodes = [
      { id: 'in', type: 'input' },
      { id: 'x', type: 'align', params: { threads: 4 } },
      { id: 'y', type: 'align', params: { threads: 4 } },
      { id: 'z', type: 'align', params: { threads: 4 } },
    ];
    const rec = recommendComputeSpec(nodes, edges([['in', 'x'], ['in', 'y'], ['in', 'z']]), {});
    expect(rec.vcpu).toBe(12);
  });

  it('falls back to registry thread defaults when params are unset', () => {
    const objectInfo = {
      align: { input_types: { required: { threads: { default: 6 } } } },
    };
    const rec = recommendComputeSpec([{ id: 'a', type: 'align' }], [], objectInfo);
    expect(rec.vcpu).toBe(6);
  });

  it('routes to the A10 worker when any node requires a GPU', () => {
    const objectInfo = { fold: { requires_gpu: true } };
    const rec = recommendComputeSpec(
      [{ id: 'f', type: 'fold' }],
      [],
      objectInfo,
    );
    expect(rec.gpuCount).toBe(1);
    expect(rec.vcpu).toBeGreaterThanOrEqual(4);
    expect(rec.ramGb).toBeGreaterThanOrEqual(16);
  });

  it('respects cycles without hanging', () => {
    const nodes = [
      { id: 'a', type: 'x', params: { threads: 4 } },
      { id: 'b', type: 'y', params: { threads: 4 } },
    ];
    const rec = recommendComputeSpec(nodes, edges([['a', 'b'], ['b', 'a']]), {});
    expect(rec.vcpu).toBeGreaterThan(0);
  });
});

describe('specFromRecommendation', () => {
  it('clamps a CPU recommendation into the free-plan caps', () => {
    const spec = specFromRecommendation(
      { vcpu: 32, ramGb: 128, gpuCount: 0, basis: 'x' },
      capsForPlanName('free'),
    );
    expect(spec).toEqual({ kind: 'custom', vcpu: 4, ramGb: 16 });
  });
  it('maps a GPU recommendation onto the gpu kind with bounds', () => {
    const spec = specFromRecommendation(
      { vcpu: 8, ramGb: 32, gpuCount: 1, basis: 'x' },
      capsForPlanName('professional'),
    );
    expect(spec).toEqual({ kind: 'gpu', vcpu: 8, ramGb: 32, gpuCount: 1 });
  });
});

describe('specFromRecommendation with the machines of the website', () => {
  const machine = (vcpu: number, ramGb: number) => ({ vcpu, ramGb, inPlan: true });
  const MACHINES = [machine(2, 8), machine(2, 16), machine(4, 16), machine(4, 32), machine(6, 24)];
  const need = (vcpu: number, ramGb: number, machines: typeof MACHINES | null = MACHINES) =>
    specFromRecommendation({ vcpu, ramGb, gpuCount: 0, basis: 'x' }, { maxVcpu: 6, maxRamGb: 32 }, OFFLINE_RATES, machines);

  it('takes the first one that covers the need, and the largest when none does', () => {
    expect(need(2, 8)).toEqual({ kind: 'custom', vcpu: 2, ramGb: 8 });
    expect(need(3, 12)).toEqual({ kind: 'custom', vcpu: 4, ramGb: 16 });
    expect(need(2, 17)).toEqual({ kind: 'custom', vcpu: 4, ramGb: 32 });
    expect(need(64, 256)).toEqual({ kind: 'custom', vcpu: 6, ramGb: 24 });
  });
  it('takes any size within the plan where the website names none', () => {
    expect(need(3, 12, null)).toEqual({ kind: 'custom', vcpu: 3, ramGb: 12 });
    expect(need(64, 256, [])).toEqual({ kind: 'custom', vcpu: 6, ramGb: 32 });
  });
});

describe('explicit Dorado CPU capability', () => {
  const info = { dorado_basecaller: { requires_gpu: true }, esmfold_predict: { requires_gpu: true } };
  const node = (extra: Record<string, unknown> = {}) => ({ id: 'call', type: 'dorado_basecaller', params: { device: 'cpu' }, ...extra });

  it('recommends and serializes normal free-plan CPU compute for an unbound literal', () => {
    const recommendation = recommendComputeSpec([node()], [], info);
    expect(recommendation.gpuCount).toBe(0);
    const spec = specFromRecommendation(recommendation, capsForPlanName('free'));
    expect(spec.kind).toBe('custom');
    expect(specToRunBody(spec)).toEqual({ compute: { vcpu: 2, ramGb: 8 } });
    expect(info.dorado_basecaller.requires_gpu).toBe(true);
  });

  it.each(['auto', 'cuda:0', 'cuda:all', '', 'CPU', ' cpu ', undefined, null, 0, {}, [], '{{device}}'])(
    'keeps GPU recommendation for device=%j', device => {
      expect(recommendComputeSpec([node({ params: { device } })], [], info).gpuCount).toBe(1);
    },
  );

  it.each([
    { inputs: { device: 'cuda:0' } }, { widgets: { device: 'cpu' } },
    { inputs: null }, { widgets: [] }, { params: null },
  ])('keeps conflicting and malformed %j conservative', extra => {
    expect(recommendComputeSpec([node(extra)], [], info).gpuCount).toBe(1);
  });

  it.each([
    { to: { node: 'call', input: 'device' } },
    { target_node: 'call', target_input: 'device' },
    { to_node: 'call', to_input: 'device' },
    { to: 'call', input: 'device' },
  ])('connected device %j cannot exempt GPU', edge => {
    expect(recommendComputeSpec([node()], [edge as never], info).gpuCount).toBe(1);
  });

  it('keeps nested bindings and mixed GPU graphs on GPU compute', () => {
    const nested = { id: 'sub', type: 'subgraph', params: {
      workflow: { nodes: [node()], edges: [] },
      input_ports: [{ innerNodeId: 'call', innerSlot: 'device' }],
    } };
    expect(recommendComputeSpec([nested], [], info).gpuCount).toBe(1);
    expect(recommendComputeSpec([node(), { id: 'fold', type: 'esmfold_predict' }], [], info).gpuCount).toBe(1);
    expect(recommendComputeSpec([node()], [{ to: { node: 'call', input: 'model' } }], info).gpuCount).toBe(0);
  });
});
