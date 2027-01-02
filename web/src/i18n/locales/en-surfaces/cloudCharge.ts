// What a cloud run is charged for, in the words of the website's price list
// (CHARGE_RULE_SHORT in its lib/pricing.ts). Shown wherever a person chooses a
// machine or is asked before a run; each of these loads on first use.
import { addSurfaceStrings } from '../../surfaceStrings';

export default addSurfaceStrings({
  cloudCharge: {
    rule: 'You pay by the second from the moment your machine has started until it is switched off, also when you cancel. Looking for a machine is free.',
    ruleEach: 'For each run you pay by the second from the moment its machine has started until it is switched off, also when you cancel. Looking for a machine is free.',
  },
});
