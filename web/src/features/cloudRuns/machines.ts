// The machines BioNodulo Cloud has for a run on CPUs. The website names them in
// its answer to POST /api/billing/estimate (computeRates.ts), cheapest first, so
// that the list and its order stand in one place: a size gets the first machine
// that covers it. A website older than the list names none, and any size can be
// chosen then. `machines`, `machine` and `requested` are outside the shared
// contract.

import { atom } from 'jotai';
import i18n from '../../i18n';
import { getMcpRuntime } from '../../mcp/runtime';
import { toast } from '../../state/notifications';
import '../../i18n/locales/en-surfaces/compute';

export interface Size {
  vcpu: number;
  ramGb: number;
}

export interface Machine extends Size {
  /** Whether the team's plan may use it. */
  inPlan: boolean;
}

/** The size chosen before the website said which machines it has, when its run now gets a larger one. */
export const askedSizeAtom = atom<Size | null>(null);

const isSize = (value: unknown): value is Size => {
  const { vcpu, ramGb } = (value ?? {}) as Partial<Record<keyof Size, unknown>>;
  return [vcpu, ramGb].every(amount => typeof amount === 'number' && Number.isFinite(amount) && amount > 0);
};

/** The machines of an answer; null when it names none. */
export function readMachines(value: unknown): Machine[] | null {
  if (!Array.isArray(value) || value.length === 0 || !value.every(isSize)) return null;
  return (value as Array<Size & { inPlan?: unknown }>).map(({ vcpu, ramGb, inPlan }) => ({ vcpu, ramGb, inPlan: inPlan !== false }));
}

export const sameSize = (one: Size, other: Size) => one.vcpu === other.vcpu && one.ramGb === other.ramGb;
export const covers = (machine: Size, size: Size) => machine.vcpu >= size.vcpu && machine.ramGb >= size.ramGb;

/** The machine a size gets; undefined when none is that large. */
export function machineFor(size: Size, machines: readonly Machine[]): Machine | undefined {
  return machines.find(machine => covers(machine, size));
}

export const sizeText = ({ vcpu, ramGb }: Size) => `${vcpu} vCPU, ${ramGb} GB`;

/**
 * Says that a run that was just submitted got a larger machine than the size it
 * asked for. It happens with a size from before the machines were known here. In
 * a chat the person has read it in the question before the run.
 */
export function sayLargerMachine(machine: unknown): void {
  const requested = (machine as { requested?: unknown } | null)?.requested;
  if (getMcpRuntime() || !isSize(machine) || !isSize(requested)) return;
  toast.info(i18n.t('compute.largerTitle'), {
    id: 'compute.largerMachine', // one for a whole batch
    message: i18n.t('compute.choseNext', { need: sizeText(requested), machine: sizeText(machine) }),
  });
}
