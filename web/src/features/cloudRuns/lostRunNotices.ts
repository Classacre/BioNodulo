// The two messages about a stopped cloud run whose answer was lost: that it may
// still start, and that it turned up and was cancelled. Loaded when that first
// happens. The cancel itself never waits for this module: in a tab from before
// an update it cannot be fetched any more, and its callers then show the usual
// messages.

import i18n from '../../i18n';
import { dismissNotification, toast } from '../../state/notifications';
import '../../i18n/locales/en-surfaces/lostRun';

/** The one toast of both messages. */
const LOST_RUN_TOAST_ID = 'runs:lost-after-stop';

const nameOf = (workflowName: string | undefined) => workflowName || i18n.t('common.untitled');

/** Stop went ahead, and the answer to the run then on its way was lost. Stays until it is closed or the run is found. */
export function lostAfterStop(workflowName?: string): void {
  toast.warning(i18n.t('lostRun.mayStartTitle', { name: nameOf(workflowName) }), {
    id: LOST_RUN_TOAST_ID, message: i18n.t('lostRun.mayStartMessage'), duration: 0,
  });
}

/** The run turned up and something else says what became of it: nothing may still start. */
export function lostRunFound(): void {
  dismissNotification(LOST_RUN_TOAST_ID);
}

/** The run turned up and was cancelled: takes the place of the first message. */
export function cancelledLate(workflowName?: string): void {
  toast.info(i18n.t('lostRun.cancelledTitle'), {
    id: LOST_RUN_TOAST_ID, message: i18n.t('lostRun.cancelledMessage', { name: nameOf(workflowName) }),
  });
}
