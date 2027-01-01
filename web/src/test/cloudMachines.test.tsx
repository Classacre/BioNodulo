// The machines the website names for a cloud run: one is chosen in the Compute
// panel, and every surface names and asks for the machine that is charged.
import { act, createElement } from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const submitted = vi.hoisted(() => vi.fn());
vi.mock('../mcp/runtime', () => ({ getMcpRuntime: vi.fn() }));
vi.mock('../api/website', async importOriginal => ({
  ...await importOriginal<typeof import('../api/website')>(), submitCloudRun: submitted,
}));

import { submitCloudRun } from '../api/runs';
import { configureWebsiteApi } from '../api/session';
import ComputePanel from '../components/panels/ComputePanel';
import type { RecommenderNode } from '../features/cloudRuns/computeSizing';
import { forgetComputeTerms, loadComputeRates } from '../features/cloudRuns/computeRates';
import { askedSizeAtom } from '../features/cloudRuns/machines';
import { setLanguage } from '../i18n';
import { getMcpRuntime, type McpCloudRuntime } from '../mcp/runtime';
import { cloudAccountAtom, cloudConfigAtom, computeAutoAtom, computeSpecAtom } from '../state/appAtoms';
import { dismissNotification, getNotificationsSnapshot } from '../state/notifications';
import type { Workflow } from '../types';
import { OFFLINE_RATES, specToRunBody, type ComputeSpec } from '../utils/computeSpec';

const store = getDefaultStore();

/** The website's own list, cheapest first: 20 vCPU / 96 GB gets 24 / 96, which costs less than 20 / 160. */
const SIZES = [
  [2, 8], [2, 16], [4, 16], [4, 32], [6, 24], [6, 48], [8, 32], [8, 64], [12, 48], [12, 96], [16, 64], [16, 128], [20, 80],
  [24, 96], [20, 160], [24, 192], [32, 128], [32, 256], [64, 256], [64, 512], [96, 384], [96, 768], [128, 512], [128, 1024],
];
function estimate(plan: 'free' | 'team') {
  const inPlan = ([, ramGb]: number[]) => plan === 'team' || ramGb <= 16;
  return {
    allowed: true, plan, rates: OFFLINE_RATES,
    caps: plan === 'team' ? { maxRamGb: 1024, maxVcpu: 128 } : { maxRamGb: 16, maxVcpu: 4 },
    machines: SIZES.map(size => ({ vcpu: size[0], ramGb: size[1], creditsPerHour: 1, inPlan: inPlan(size) })),
  };
}

const fetchMock = vi.fn();
const answer = (body: unknown) => fetchMock.mockImplementation(async () => Response.json(body));
const threads = (count: number): RecommenderNode[] => [{ id: 'a', type: 'align', params: { threads: count } }];

async function open({ spec = { kind: 'custom', vcpu: 2, ramGb: 16 }, auto = false, nodes = [] as RecommenderNode[] }: {
  spec?: ComputeSpec; auto?: boolean; nodes?: RecommenderNode[];
} = {}) {
  act(() => { store.set(computeSpecAtom, spec); store.set(computeAutoAtom, auto); });
  render(createElement(ComputePanel, { onClose: () => {}, nodes, edges: [], objectInfo: {} }));
  await act(async () => { await new Promise(resolve => setTimeout(resolve, 0)); });
}

const machines = () => screen.queryAllByRole('radio').map(radio => radio.getAttribute('aria-label'));
const chosen = () => screen.getAllByRole('radio').filter(radio => (radio as HTMLInputElement).checked).map(radio => radio.getAttribute('aria-label'));
const note = () => screen.getByRole('status').textContent;

beforeEach(() => {
  localStorage.clear();
  configureWebsiteApi(null);
  forgetComputeTerms();
  fetchMock.mockReset();
  vi.stubGlobal('fetch', fetchMock);
  store.set(askedSizeAtom, null);
  store.set(cloudConfigAtom, {
    editorMode: true, user: { id: 'user-a', name: 'Ada', email: 'ada@example.test' }, team: { id: 'team-a', name: 'Lab' },
    accountUrl: null, clerkPublishableKey: null, oauth: null,
  });
  store.set(cloudAccountAtom, { plan: 'team', credits: { remaining: 1, total: 1 } });
});

afterEach(async () => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  for (const { id } of getNotificationsSnapshot()) dismissNotification(id);
  store.set(computeAutoAtom, true);
  store.set(cloudAccountAtom, null);
  store.set(cloudConfigAtom, null);
  await setLanguage('en');
});

describe('choosing a machine', () => {
  it('offers every machine of a paid plan with its price, and stores and sends the one picked', async () => {
    answer(estimate('team'));
    await open();
    expect(machines()).toHaveLength(24);
    expect(machines().slice(0, 4)).toEqual([
      '2 vCPU, 8 GB, 9 credits / hr', '2 vCPU, 16 GB, 11 credits / hr', '4 vCPU, 16 GB, 18 credits / hr', '4 vCPU, 32 GB, 22 credits / hr',
    ]);
    expect(chosen()).toEqual(['2 vCPU, 16 GB, 11 credits / hr']);
    expect(screen.queryByRole('slider', { name: /vCPU|RAM/ })).toBeNull();
    fireEvent.click(screen.getByRole('radio', { name: /^20 vCPU, 160 GB/ }));
    expect(chosen()).toEqual(['20 vCPU, 160 GB, 112 credits / hr']);
    expect(specToRunBody(store.get(computeSpecAtom))).toEqual({ compute: { vcpu: 20, ramGb: 160 } });
    expect(note()).toBe('');
  });

  it('says from when to when a machine is paid for, in both languages', async () => {
    answer(estimate('team'));
    await open();
    expect(screen.getByText('You pay by the second from the moment your machine has started until it is switched off, also when you cancel. Looking for a machine is free.'))
      .toBeInTheDocument();
    await act(() => setLanguage('es'));
    expect(screen.getByText(/^Pagas por segundo desde que tu máquina ha arrancado hasta que se apaga, también si cancelas\. Buscar una máquina es gratis\.$/))
      .toBeInTheDocument();
  });

  it('offers the machines of the free plan only', async () => {
    store.set(cloudAccountAtom, { plan: 'free', credits: { remaining: 1, total: 1 } });
    answer(estimate('free'));
    await open();
    expect(machines()).toEqual(['2 vCPU, 8 GB, 9 credits / hr', '2 vCPU, 16 GB, 11 credits / hr', '4 vCPU, 16 GB, 18 credits / hr']);
    expect(screen.getByText('Free plan is capped at 4 vCPU / 16 GB. Upgrade to use larger machines.')).toBeTruthy();
  });

  it('goes back to the machine that covers the worker when the GPU is taken away', async () => {
    answer(estimate('team'));
    await open({ spec: { kind: 'gpu', vcpu: 9, ramGb: 40, gpuCount: 1 } });
    expect(machines()).toEqual([]);
    fireEvent.change(screen.getByRole('slider', { name: /GPU/ }), { target: { value: '0' } });
    expect(store.get(computeSpecAtom)).toEqual({ kind: 'custom', vcpu: 12, ramGb: 48 });
  });
});

describe('a machine larger than the need', () => {
  it('is named for a workflow, in both languages', async () => {
    answer(estimate('team'));
    await open({ auto: true, nodes: threads(3) });
    expect(store.get(computeSpecAtom)).toEqual({ kind: 'custom', vcpu: 4, ramGb: 16 });
    expect(note()).toBe('Needs 3 vCPU, 12 GB: the next machine is 4 vCPU, 16 GB.');
    await act(() => setLanguage('es'));
    expect(note()).toBe('Necesita 3 vCPU, 12 GB: la máquina siguiente es 4 vCPU, 16 GB.');
  });

  it('says nothing when a machine has just the size that is needed', async () => {
    answer(estimate('team'));
    await open({ auto: true, nodes: threads(8) });
    expect(store.get(computeSpecAtom)).toEqual({ kind: 'custom', vcpu: 8, ramGb: 32 });
    expect(note()).toBe('');
  });

  it('says what a workflow needs when the plan has no such machine', async () => {
    store.set(cloudAccountAtom, { plan: 'free', credits: { remaining: 1, total: 1 } });
    answer(estimate('free'));
    await open({ auto: true, nodes: threads(8) });
    expect(store.get(computeSpecAtom)).toEqual({ kind: 'custom', vcpu: 4, ramGb: 16 });
    expect(note()).toBe('Needs 8 vCPU, 32 GB: the largest machine of your plan is 4 vCPU, 16 GB.');
  });

  it('is named for a size chosen in an earlier session, until another is picked', async () => {
    answer(estimate('team'));
    await open({ spec: { kind: 'custom', vcpu: 2, ramGb: 17 } });
    expect(chosen()).toEqual(['4 vCPU, 32 GB, 22 credits / hr']);
    expect(store.get(computeSpecAtom)).toEqual({ kind: 'custom', vcpu: 4, ramGb: 32 });
    expect(note()).toBe('You chose 2 vCPU, 17 GB: the next machine is 4 vCPU, 32 GB.');
    fireEvent.click(screen.getByRole('radio', { name: /^2 vCPU, 16 GB/ }));
    expect(note()).toBe('');
  });

  it('leaves a size above the largest machine, and a machine above the plan, as they are and says how far the plan goes', async () => {
    answer(estimate('team'));
    await open({ spec: { kind: 'custom', vcpu: 200, ramGb: 800 } });
    expect(chosen()).toEqual([]);
    expect(store.get(computeSpecAtom)).toEqual({ kind: 'custom', vcpu: 200, ramGb: 800 });
    expect(note()).toBe('You chose 200 vCPU, 800 GB: the largest machine of your plan is 128 vCPU, 1024 GB.');
  });
});

describe('without the list of machines', () => {
  it('any size can be chosen with an older website, as before', async () => {
    answer({ ...estimate('team'), machines: undefined });
    await open({ spec: { kind: 'custom', vcpu: 2, ramGb: 20 } });
    expect(machines()).toEqual([]);
    fireEvent.change(screen.getByRole('slider', { name: /vCPU/ }), { target: { value: '3' } });
    expect(store.get(computeSpecAtom)).toEqual({ kind: 'custom', vcpu: 3, ramGb: 20 });
    expect(note()).toBe('');
  });

  it.each([[[]], [[{ vcpu: 2 }]], ['all'], [[{ vcpu: 0, ramGb: 8 }]]])('an answer that names none that is one (%j) counts as none', async list => {
    answer({ ...estimate('team'), machines: list });
    await open();
    expect(screen.getByRole('slider', { name: /vCPU/ })).toBeTruthy();
  });

  it('nothing is chosen while the website is asked, and any size after five seconds', async () => {
    vi.useFakeTimers();
    let late!: (response: Response) => void;
    fetchMock.mockImplementation(() => new Promise(resolve => { late = resolve; }));
    act(() => { store.set(computeSpecAtom, { kind: 'custom', vcpu: 2, ramGb: 16 }); store.set(computeAutoAtom, false); });
    render(createElement(ComputePanel, { onClose: () => {}, nodes: [], edges: [], objectInfo: {} }));
    await act(() => vi.advanceTimersByTimeAsync(4_999));
    expect(screen.getByText('Asking BioNodulo Cloud for its machines…')).toBeTruthy();
    expect(screen.queryByRole('slider', { name: /vCPU/ })).toBeNull();
    await act(() => vi.advanceTimersByTimeAsync(1));
    expect(screen.getByRole('slider', { name: /vCPU/ })).toBeTruthy();
    late(Response.json(estimate('team')));
    await act(() => vi.advanceTimersByTimeAsync(0));
    expect(machines()).toHaveLength(24);
  });
});

describe('outside the panel', () => {
  it('a question that names a price finds the machine in place of a size between two', async () => {
    answer(estimate('team'));
    store.set(computeSpecAtom, { kind: 'custom', vcpu: 20, ramGb: 96 });
    await loadComputeRates();
    expect(store.get(computeSpecAtom)).toEqual({ kind: 'custom', vcpu: 24, ramGb: 96 });
    expect(JSON.parse(localStorage.getItem('bionodulo.cloud.computeSpec')!)).toEqual({ kind: 'custom', vcpu: 24, ramGb: 96 });
  });

  const run = () => submitCloudRun({ name: 'Flow', nodes: [], edges: [] } as unknown as Workflow, { compute: { compute: { vcpu: 2, ramGb: 17 } } }, {
    ensureOwner: () => {}, persist: async () => ({ id: 'workflow-1' }),
  });
  const messages = () => getNotificationsSnapshot().map(({ title, message }) => [title, message]);
  const machine = { vcpu: 4, ramGb: 32, creditsPerHour: 22, requested: { vcpu: 2, ramGb: 17 } };
  const settle = async () => { await vi.dynamicImportSettled(); };

  it('a run that got a larger machine than it asked for says so once, for a batch too', async () => {
    submitted.mockResolvedValue({ runId: 'run-1', status: 'queued', machine, notice: 'In English.' });
    expect(await run()).toMatchObject({ run_id: 'run-1' });
    await run();
    await settle();
    expect(messages()).toEqual([
      ['The run uses a larger machine and is charged for it', 'You chose 2 vCPU, 17 GB: the next machine is 4 vCPU, 32 GB.'],
    ]);
  });

  it('a run that got what it asked for, and the answer of an older website, say nothing', async () => {
    submitted.mockResolvedValueOnce({ runId: 'run-1', status: 'queued', machine: { ...machine, requested: { vcpu: 4, ramGb: 32 } } });
    await run();
    submitted.mockResolvedValueOnce({ runId: 'run-2', status: 'queued' });
    await run();
    await settle();
    expect(messages()).toEqual([]);
  });

  it('a chat has said it in the question before the run', async () => {
    vi.mocked(getMcpRuntime).mockReturnValue({} as McpCloudRuntime);
    submitted.mockResolvedValue({ runId: 'run-1', status: 'queued', machine, notice: 'In English.' });
    await run();
    await settle();
    vi.mocked(getMcpRuntime).mockReturnValue(undefined);
    expect(messages()).toEqual([]);
  });
});
