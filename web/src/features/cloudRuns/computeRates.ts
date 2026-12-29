// The prices and limits the website applies to a cloud run, for the Compute
// panel: POST /api/billing/estimate answers the rates it bills with and the
// plan's largest machine. Asked once per account, team and plan; until it has
// answered, when it cannot, and for a person without a cloud account, the
// panel shows the editor's own copy.

import { useEffect, useState } from 'react';
import { getDefaultStore, useAtomValue, useSetAtom } from 'jotai';
import type { ComputeCaps, ComputeEstimate, ComputeRates } from '@bionodulo/contract';
import { websiteRequest } from '../../api/website';
import { authUserAtom, cloudAccountAtom, cloudAccountReadyAtom, cloudConfigAtom, computeRatesAtom } from '../../state/appAtoms';
import { logError } from '../../state/logging';
import { capsForPlanName } from '../../utils/computeSpec';

interface ComputeTerms {
  rates: ComputeRates | null;
  caps: ComputeCaps | null;
  plan: string | null;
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
  const answer = await response.json() as Partial<ComputeEstimate> | null;
  const caps = answer?.caps;
  return {
    rates: validRates(answer?.rates),
    caps: caps && isAmount(caps.maxVcpu) && isAmount(caps.maxRamGb) ? caps : null,
    plan: answer?.plan ?? null,
  };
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

/** How long a question that names a price waits for the website's. */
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
  if (terms?.rates) store.set(computeRatesAtom, terms.rates);
  return store.get(computeRatesAtom);
}

/** For tests: forget every answer. */
export function forgetComputeTerms(): void {
  answers.clear();
}

/** The rates in use (also by the run submission), the plan and its limits. */
export function useComputeTerms(): { rates: ComputeRates; caps: Pick<ComputeCaps, 'maxVcpu' | 'maxRamGb'>; plan: string | null } {
  const config = useAtomValue(cloudConfigAtom);
  const user = useAtomValue(authUserAtom);
  const ready = useAtomValue(cloudAccountReadyAtom);
  const accountPlan = useAtomValue(cloudAccountAtom)?.plan ?? null;
  const rates = useAtomValue(computeRatesAtom);
  const setRates = useSetAtom(computeRatesAtom);
  const key = termsKey(config?.user?.id ?? user?.id, config?.team?.id, accountPlan);
  const [terms, setTerms] = useState<{ key: string; value: ComputeTerms } | null>(null);

  useEffect(() => {
    if (!ready) return;
    let current = true;
    loadTerms(key).then(value => {
      if (!current) return;
      if (value.rates) setRates(value.rates);
      setTerms({ key, value });
    }, error => logError('cloud.computeRates', error));
    return () => { current = false; };
  }, [ready, key, setRates]);

  const answered = ready && terms?.key === key ? terms.value : null;
  const plan = accountPlan ?? answered?.plan ?? null;
  return { rates, caps: answered?.caps ?? capsForPlanName(plan), plan };
}
