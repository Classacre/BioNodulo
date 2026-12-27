// What is said when a cloud run could not be started for a reason of the
// account, or was started in an account that is no longer the open one, and
// the way from a run of the desktop app to its workflow on the website. Loaded
// when that is first needed, not when the editor starts.

import { getDefaultStore } from 'jotai';
import { CloudRunSubmissionError, WebsiteApiError } from '../../api/website';
import type { SampleSheetRun } from '../../components/modals/BatchSampleSheetModal';
import { cloudAccount } from '../../auth/authStorage';
import i18n from '../../i18n';
import '../../i18n/locales/en-surfaces/accountNotices';
import '../../i18n/locales/en-surfaces/formerAccountRun';
import '../../i18n/locales/en-surfaces/nonCommercialSteps';
import { cloudConfigAtom } from '../../state/appAtoms';
import { logError } from '../../state/logging';
import { toast } from '../../state/notifications';
import { accountUrlFrom } from '../../utils/accountUrl';
import { openExternal } from '../../utils/links';
import { cloudTrouble } from '../cloudRuns/accountNotices';
import type { NonCommercialStep } from '../issues/useRunGate';

/**
 * Why the desktop's Run on Cloud did not start, in the words the Account panel
 * has for it: no answer from the website, a sign-in it refuses, no team yet.
 * Null for anything else, whose own words are shown: the website's refusal of
 * the run, or what it says of the person's rights.
 */
export function accountTrouble(error: unknown): string | null {
  if (error instanceof CloudRunSubmissionError) return null;
  // What fetch throws when there is no answer.
  if (error instanceof TypeError) {
    logError('cloud.run.noAnswer', error);
    return i18n.t('accountNotices.noAnswer');
  }
  if (!(error instanceof WebsiteApiError)) return null;
  // Nobody is signed in any more: the error asks to sign in.
  if (error.status === 401) return cloudAccount() ? i18n.t('accountNotices.refused') : null;
  return cloudTrouble(error) === 'noTeam' ? i18n.t('accountNotices.noTeam') : null;
}

/**
 * Says that the cloud will not run this workflow, because a step of it starts a
 * program that may be used for research nobody pays for. BioNodulo's cloud is
 * paid for, so a run there would be BioNodulo taking money for somebody else's
 * program; on the person's own computer the step runs as it always did. The
 * website refuses such a submission too (useRunGate.ts, passesLicenseGate).
 */
export function tellNonCommercialSteps(steps: readonly NonCommercialStep[]): void {
  const names = steps.map(step => step.title).join(', ');
  toast.error(i18n.t('nonCommercialSteps.title'), {
    message: i18n.t('nonCommercialSteps.message', { count: steps.length, names, reason: steps[0].reason }),
    duration: 0,
  });
}

/** The website started the run, and the account was changed before its answer came. Returns the line for the console. */
export function tellFormerAccountRun(name: string, row?: SampleSheetRun): string {
  const title = i18n.t('formerAccountRun.title');
  const message = row
    ? i18n.t('formerAccountRun.sheetMessage', { row: row.rowIndex + 1, name: row.name })
    : i18n.t('formerAccountRun.message', { name: name || i18n.t('common.untitled') });
  toast.warning(title, { message, duration: 0 });
  return `${title}. ${message}`;
}

/** Opens a workflow stored in the cloud in the hosted editor, in the browser. */
export function openOnWebsite(cloudWorkflowId: string): void {
  const website = accountUrlFrom(getDefaultStore().get(cloudConfigAtom)?.accountUrl);
  openExternal(`${website}/build/?workflow=${encodeURIComponent(cloudWorkflowId)}`);
}
