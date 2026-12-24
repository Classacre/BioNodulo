import { act, createElement } from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { ComputeEstimate, ComputeRates } from '@bionodulo/contract';
import { configureWebsiteApi } from '../api/session';
import ComputePanel from '../components/panels/ComputePanel';
import { forgetComputeTerms } from '../features/cloudRuns/computeRates';
import { cloudAccountAtom, computeAutoAtom, computeRatesAtom, computeSpecAtom } from '../state/appAtoms';
import { OFFLINE_RATES, specCreditsPerHour, specToRunBody, type ComputeSpec } from '../utils/computeSpec';

vi.mock('../mcp/runtime', () => ({ getMcpRuntime: () => undefined }));

const store = getDefaultStore();
// Every number differs from the editor's own copy.
const RATES: ComputeRates = {
  creditPerVcpuSecond: 0.002, creditPerGbSecond: 0.0004,
  gpu: { creditPerSecondPerGpu: 0.05, minVcpu: 8, maxVcpu: 96, minRamGb: 32, maxRamGb: 384, maxGpuCount: 8 },
};

function estimate(patch: Partial<ComputeEstimate> = {}): Partial<ComputeEstimate> {
  return {
    allowed: true, creditsPerHour: 1, vcpu: 2, ramGb: 16, gpuCount: null, plan: 'team', rates: RATES,
    caps: { maxRamGb: 768, maxVcpu: 192, allowsCustom: true, allowedProfiles: ['gpu'] }, ...patch,
  };
}

const fetchMock = vi.fn();
const answer = (body: unknown, status = 200) => fetchMock.mockImplementation(async () => new Response(JSON.stringify(body), { status }));

async function open(spec: ComputeSpec) {
  act(() => { store.set(computeSpecAtom, spec); });
  const view = render(createElement(ComputePanel, { onClose: () => {}, nodes: [], edges: [], objectInfo: {} }));
  await act(async () => { await Promise.resolve(); });
  await act(async () => { await new Promise(resolve => setTimeout(resolve, 0)); });
  return view;
}

const quoted = (credits: number) => screen.getAllByText((_text, element) => element?.children.length === 0
  && element.textContent === credits.toLocaleString());
const slider = (name: RegExp) => screen.getByRole('slider', { name });
const bounds = (name: RegExp) => [slider(name).getAttribute('min'), slider(name).getAttribute('max')].map(Number);

beforeEach(() => {
  localStorage.clear();
  configureWebsiteApi(null);
  forgetComputeTerms();
  fetchMock.mockReset();
  vi.stubGlobal('fetch', fetchMock);
  store.set(computeAutoAtom, false);
  store.set(cloudAccountAtom, { plan: 'team', credits: { remaining: 1, total: 1 } });
});

afterEach(() => {
  store.set(computeRatesAtom, OFFLINE_RATES);
  store.set(cloudAccountAtom, null);
  vi.unstubAllGlobals();
});

describe('the Compute panel', () => {
  it('shows the website\'s prices and limits', async () => {
    answer(estimate());
    await open({ kind: 'gpu', vcpu: 16, ramGb: 64, gpuCount: 2 });
    expect(fetchMock).toHaveBeenCalledExactlyOnceWith('/api/billing/estimate', expect.objectContaining({ method: 'POST' }));
    // 2 GPUs at 0.05, and the larger of 16 * 0.002 and 64 * 0.0004.
    expect(quoted(Math.round((0.1 + 0.032) * 3600))).not.toHaveLength(0);
    expect(bounds(/GPU/)).toEqual([0, 8]);
    expect(bounds(/vCPU/)).toEqual([8, 96]);
    expect(bounds(/RAM/)).toEqual([64, 384]);
  });

  it('limits a CPU machine to what the website says the plan allows', async () => {
    answer(estimate({ plan: 'free', caps: { maxRamGb: 24, maxVcpu: 6, allowsCustom: true, allowedProfiles: ['gpu'] } }));
    store.set(cloudAccountAtom, { plan: 'free', credits: { remaining: 1, total: 1 } });
    await open({ kind: 'custom', vcpu: 2, ramGb: 16 });
    expect(bounds(/vCPU/)).toEqual([1, 6]);
    expect(bounds(/RAM/)).toEqual([8, 24]);
    expect(screen.getByText(/capped at 6 vCPU \/ 24 GB/)).toBeTruthy();
  });

  it('submits a size within the limits it shows', async () => {
    answer(estimate());
    await open({ kind: 'gpu', vcpu: 16, ramGb: 64, gpuCount: 1 });
    fireEvent.change(slider(/vCPU/), { target: { value: '96' } });
    fireEvent.change(slider(/RAM/), { target: { value: '384' } });
    fireEvent.change(slider(/GPU/), { target: { value: '8' } });
    expect(specToRunBody(store.get(computeSpecAtom), store.get(computeRatesAtom)))
      .toEqual({ resourceProfile: 'gpu', customVcpu: 96, customMemoryGb: 384, gpuCount: 8 });
  });

  it.each([
    ['cannot be reached', () => fetchMock.mockRejectedValue(new TypeError('offline'))],
    ['refuses', () => answer({ error: 'Unauthorized' }, 401)],
    ['does not say its rates', () => answer(estimate({ rates: undefined }))],
    ['answers rates that are no prices', () => answer(estimate({ rates: { ...RATES, creditPerVcpuSecond: 0 } }))],
  ])('shows the editor\'s own copy when the website %s', async (_when, prepare) => {
    vi.spyOn(console, 'error').mockImplementation(() => {});
    prepare();
    const spec: ComputeSpec = { kind: 'gpu', vcpu: 16, ramGb: 64, gpuCount: 2 };
    await open(spec);
    expect(quoted(specCreditsPerHour(spec, OFFLINE_RATES))).not.toHaveLength(0);
    expect(bounds(/GPU/)).toEqual([0, 4]);
    expect(bounds(/vCPU/)[1]).toBe(64);
  });

  it('asks once per session and plan, and again after a request that failed', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => {});
    fetchMock.mockRejectedValueOnce(new TypeError('offline'));
    const spec: ComputeSpec = { kind: 'custom', vcpu: 2, ramGb: 16 };
    (await open(spec)).unmount();
    answer(estimate());
    (await open(spec)).unmount();
    (await open(spec)).unmount();
    expect(fetchMock).toHaveBeenCalledTimes(2);
    act(() => { store.set(cloudAccountAtom, { plan: 'enterprise', credits: { remaining: 1, total: 1 } }); });
    await open(spec);
    expect(fetchMock).toHaveBeenCalledTimes(3);
  });
});
