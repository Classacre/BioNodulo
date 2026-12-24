// The compute strings. Only surfaces that load on first use show them. The
// modules that show them import this file, so the strings arrive in their
// chunk, before they first render.
import { addSurfaceStrings } from '../../surfaceStrings';

export default addSurfaceStrings({
  compute: {
    autoEnable: 'Use auto',
    autoOff: 'Off — manual sliders in use',
    autoOn: 'Auto',
    autoSize: 'Auto-size for this workflow',
    autoTitle: 'Match CPU/RAM/GPU to the workflow’s thread and GPU demand',
    creditsPerHour: 'credits / hr',
    freeCap: 'Free plan is capped at {{vcpu}} vCPU / {{ram}} GB. Upgrade to choose any size.',
    gpuAutoMatch: 'cheapest matching GPU instance picked for you',
    gpuCount: 'GPUs (A10)',
    none: 'None',
    ram: 'RAM (GB)',
    selected: 'Selected',
    title: 'Cloud compute',
    upgrade: 'Upgrade plan',
    vcpu: 'vCPU',
  },
});
