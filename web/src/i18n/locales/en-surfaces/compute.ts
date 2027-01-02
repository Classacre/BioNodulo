// The compute strings. Only surfaces that load on first use show them. The
// modules that show them import this file, so the strings arrive in their
// chunk, before they first render.
import { addSurfaceStrings } from '../../surfaceStrings';

export default addSurfaceStrings({
  compute: {
    autoEnable: 'Use auto',
    asking: 'Asking BioNodulo Cloud for its machines…',
    autoOff: 'Off — your own choice',
    autoOn: 'Auto',
    autoSize: 'Auto-size for this workflow',
    autoTitle: 'Match CPU/RAM/GPU to the workflow’s thread and GPU demand',
    choseLargest: 'You chose {{need}}: the largest machine of your plan is {{machine}}.',
    choseNext: 'You chose {{need}}: the next machine is {{machine}}.',
    creditsPerHour: 'credits / hr',
    freeCap: 'Free plan is capped at {{vcpu}} vCPU / {{ram}} GB. Upgrade to use larger machines.',
    gpuAutoMatch: 'cheapest matching GPU instance picked for you',
    gpuCount: 'GPUs (A10)',
    largerTitle: 'The run uses a larger machine and is charged for it',
    machine: 'Machine',
    machinePrices: 'RAM, credits / hr',
    needsLargest: 'Needs {{need}}: the largest machine of your plan is {{machine}}.',
    needsNext: 'Needs {{need}}: the next machine is {{machine}}.',
    none: 'None',
    planUnknown: 'Your plan is not known yet. Until BioNodulo Cloud answers, sizes stay within {{vcpu}} vCPU / {{ram}} GB, which every plan allows.',
    ram: 'RAM (GB)',
    selected: 'Selected',
    title: 'Cloud compute',
    upgrade: 'Upgrade plan',
    vcpu: 'vCPU',
  },
});
