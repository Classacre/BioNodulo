// Workflows a signed-out visitor made in the hosted editor were kept only in
// that browser, under the record a local editor uses for its tabs. The hosted
// editor does not open that record any more, so the first signed-in session
// offers, once, to bring its workflows into the account. The record is read
// here and never changed: it can hold the only copy of real work.

import { isHostedEditorBuild } from '../../hostedBuild';
import i18n from '../../i18n';
import { getNotificationsSnapshot, subscribeNotifications, toast } from '../../state/notifications';
import type { Workflow } from '../../types';
import { readStoredLocalWorkflows } from './localWorkflowStore';
import { isSubstantiveDraft } from './openWorkflow';

/** Set once the offer was taken or dismissed; it is not made again in this browser. */
export const LOCAL_DRAFTS_IMPORTED_KEY = 'bionodulo.local.workflows.imported';
const OFFER_ID = 'local-workflows-import';

function offerSettled(): boolean {
  try {
    return localStorage.getItem(LOCAL_DRAFTS_IMPORTED_KEY) !== null;
  } catch {
    // Storage that cannot be read holds nothing to offer.
    return true;
  }
}

function settleOffer(): void {
  try {
    localStorage.setItem(LOCAL_DRAFTS_IMPORTED_KEY, new Date().toISOString());
  } catch { /* the offer is then made again on the next visit */ }
}

/**
 * Offers to import the workflows stored in this browser, when this is the
 * hosted editor, there are any worth keeping and the offer was not settled
 * before. `importWorkflow` opens one as a new draft of the signed-in account,
 * which then saves like any other. True when the offer was shown.
 */
export function offerLocalDraftImport(importWorkflow: (workflow: Workflow) => void): boolean {
  if (!isHostedEditorBuild() || offerSettled()) return false;
  const drafts = readStoredLocalWorkflows().workflows.filter(isSubstantiveDraft);
  if (drafts.length === 0) return false;
  toast.show({
    id: OFFER_ID, tone: 'info', duration: 0, dismissible: true,
    title: i18n.t('localDrafts.offerTitle'),
    message: i18n.t('localDrafts.offerMessage'),
    actions: [{
      label: i18n.t('localDrafts.import', { count: drafts.length }),
      dismiss: true,
      onClick: () => { for (const draft of drafts) importWorkflow(draft); },
    }],
  });
  // Taking the offer and dismissing it both remove the message, and either
  // settles the offer for good.
  const unsubscribe = subscribeNotifications(() => {
    if (getNotificationsSnapshot().some(notification => notification.id === OFFER_ID)) return;
    unsubscribe();
    settleOffer();
  });
  return true;
}
