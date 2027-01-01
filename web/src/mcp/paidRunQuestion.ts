// The question before a paid run inside a chat: which machine the run gets, what
// it costs an hour, from when to when, and for whom. Loaded with the first one.
import i18n from '../i18n';
import '../i18n/locales/en-surfaces/cloudCharge';
import '../i18n/locales/en-surfaces/paidRun';
import type { DialogOptions } from '../state/dialogs';
import type { PaidRunReview } from './cloudRuntime';

export function paidRunQuestion({ workflowId, teamId, remaining, creditsPerHour, vcpu, ramGb, gpuCount, requested }: PaidRunReview): DialogOptions {
  const size = (machine: { vcpu: number; ramGb: number }) => `${machine.vcpu} vCPU / ${machine.ramGb} GB`;
  const amount = (credits: number) => credits.toLocaleString(i18n.language);
  const machine = gpuCount ? i18n.t('paidRun.withGpus', { machine: size({ vcpu, ramGb }), gpus: gpuCount }) : size({ vcpu, ramGb });
  return {
    title: i18n.t('paidRun.title'),
    message: [
      i18n.t('paidRun.machine', { workflow: workflowId, machine, team: teamId }),
      ...(requested ? [i18n.t('paidRun.larger', { need: size(requested), machine })] : []),
      i18n.t('paidRun.rate', { credits: amount(creditsPerHour), remaining: amount(remaining), rule: i18n.t('cloudCharge.rule') }),
    ].join(' '),
    confirmLabel: i18n.t('paidRun.confirm'),
    cancelLabel: i18n.t('common.cancel'),
  };
}
