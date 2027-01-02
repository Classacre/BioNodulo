// The prices, machines and limits the website applies to a cloud run, for the
// Compute panel: POST /api/billing/estimate answers the rates it bills with, the
// machines there are and the plan's largest one. Asked once per account, team and
// plan; when it cannot answer, and for a person without a cloud account, the
// panel shows the editor's own copy of the rates and limits. It has none of the
// machines: any size can be chosen then, as with a website that names none.

import { useEffect, useMemo, useState } from 'react';
import { getDefaultStore, useAtomValue, useStore } from 'jotai';
import type { ComputeCaps, ComputeEstimate, ComputeRates } from '@bionodulo/contract';
import { websiteRequest } from '../../api/website';
import {
  authUserAtom, cloudAccountAtom, cloudAccountReadyAtom, cloudConfigAtom, computeRatesAtom, computeSpecAtom,
} from '../../state/appAtoms';
import { logError } from '../../state/logging';
import { capsForPlanName, type PlanCaps } from './computeSizing';
import { askedSizeAtom, machineFor, readMachines, sameSize, type Machine } from './machines';

interface ComputeTerms {
  rates: ComputeRates | null;
  caps: ComputeCaps | null;
  plan: string | null;
  machines: Machine[] | null;
}

const isAmount = (value: unknown): value is number => typeof value === 'number' && Number.isFinite(value) && value > 0;

function validRates(rates: ComputeRates | null | undefined): ComputeRates | null {
  const gpu = rates?.gpu;
  return rates && gpu && [
    rates.creditPerVcpuSecond, rates.creditPerGbSecond, gpu.creditPerSecondPerGpu,
    gpu.minVcpu, gpu.maxVcpu, gpu.minRamGb, gpu.maxRamGb, gpu.maxGpuCount,
  ].every(isAmount) ? rates : null;
}

async function askWebsite(): Promise<ComputeTerms> {
  // The answer holds the rates and limits whatever size is asked for, so none is named.
  const response = await websiteRequest('/billing/estimate', { method: 'POST', body: '{}' });
  if (!response.ok) throw new Error(`Compute rates request failed (${response.status})`);
  const answer = await response.json() as Partial<ComputeEstimate> & { machines?: unknown } | null;
  const caps = answer?.caps;
  return {
    rates: validRates(answer?.rates),
    caps: caps && isAmount(caps.maxVcpu) && isAmount(caps.maxRamGb) ? caps : null,
    plan: answer?.plan ?? null,
    machines: readMachines(answer?.machines),
  };
}

/**
 * What the website answered, put where the rest of the editor reads it: its
 * rates, and the machine that the chosen size gets in place of that size, so
 * that every surface names and asks for the machine that is charged.
 */
function adopt(store: ReturnType<typeof useStore>, { rates, machines }: ComputeTerms): void {
  if (rates) store.set(computeRatesAtom, rates);
  const spec = store.get(computeSpecAtom);
  const machine = machines && spec.kind === 'custom' ? machineFor(spec, machines) : undefined;
  if (!machine || sameSize(machine, spec)) return;
  store.set(askedSizeAtom, { vcpu: spec.vcpu, ramGb: spec.ramGb });
  store.set(computeSpecAtom, { kind: 'custom', vcpu: machine.vcpu, ramGb: machine.ramGb });
}

const answers = new Map<string, Promise<ComputeTerms>>();

function loadTerms(key: string): Promise<ComputeTerms> {
  let answer = answers.get(key);
  if (!answer) {
    answer = askWebsite();
    // A failed request is asked again when the panel is next opened.
    answer.catch(() => answers.delete(key));
    answers.set(key, answer);
  }
  return answer;
}

/** Whose answer it is: another account, team or plan is asked for anew. */
const termsKey = (userId?: string, teamId?: string, plan?: string | null) => [userId, teamId, plan].join('\n');

/** How long a question that names a price, and the panel, wait for the website's. */
const RATES_WAIT_MS = 5_000;

/**
 * The website's prices for a question that names one, asked for now when no
 * panel has yet; those known here when it does not answer in time. They are
 * kept, so the run is asked for by the same.
 */
export async function loadComputeRates(): Promise<ComputeRates> {
  const store = getDefaultStore();
  const config = store.get(cloudConfigAtom);
  const answer = loadTerms(termsKey(config?.user?.id ?? store.get(authUserAtom)?.id, config?.team?.id, store.get(cloudAccountAtom)?.plan))
    .catch((error: unknown) => { logError('cloud.computeRates', error); return null; });
  let timer: ReturnType<typeof setTimeout> | undefined;
  const terms = await Promise.race([answer, new Promise<null>(resolve => { timer = setTimeout(() => resolve(null), RATES_WAIT_MS); })]);
  clearTimeout(timer);
  if (terms) adopt(store, terms);
  return store.get(computeRatesAtom);
}

/** For tests: forget every answer. */
export function forgetComputeTerms(): void {
  answers.clear();
}

interface TermsInUse {
  /** The rates in use, also by the run submission. */
  rates: ComputeRates;
  plan: string | null;
  caps: PlanCaps;
  /** The machines the plan may use, cheapest first; null where any size can be chosen. */
  machines: Machine[] | null;
  /** The website is being asked; no longer than RATES_WAIT_MS. */
  waiting: boolean;
}

/** What a cloud run costs and how large its machine may be. */
export function useComputeTerms(): TermsInUse {
  const config = useAtomValue(cloudConfigAtom);
  const user = useAtomValue(authUserAtom);
  const ready = useAtomValue(cloudAccountReadyAtom);
  const accountPlan = useAtomValue(cloudAccountAtom)?.plan ?? null;
  const rates = useAtomValue(computeRatesAtom);
  const store = useStore();
  const key = termsKey(config?.user?.id ?? user?.id, config?.team?.id, accountPlan);
  // The answer for a key; null when the website could not be asked.
  const [terms, setTerms] = useState<{ key: string; value: ComputeTerms | null } | null>(null);

  useEffect(() => {
    if (!ready) return;
    let current = true;
    const keep = (value: ComputeTerms | null) => { if (current) setTerms({ key, value }); };
    // Any size can be chosen from then on; an answer that comes later still counts.
    const timer = setTimeout(keep, RATES_WAIT_MS, null);
    void loadTerms(key).then(value => {
      if (current) adopt(store, value);
      keep(value);
    }, error => {
      logError('cloud.computeRates', error);
      keep(null);
    }).finally(() => clearTimeout(timer));
    return () => { current = false; clearTimeout(timer); };
  }, [ready, key, store]);

  const answered = ready && terms?.key === key ? terms : null;
  const plan = accountPlan ?? answered?.value?.plan ?? null;
  const offered = answered?.value?.machines;
  const machines = useMemo(() => offered?.filter(machine => machine.inPlan) ?? null, [offered]);
  return { rates, plan, caps: answered?.value?.caps ?? capsForPlanName(plan), machines, waiting: ready && !answered };
}
