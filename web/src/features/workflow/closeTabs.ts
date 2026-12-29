// Closing workflow tabs. A pending save is written first. What closes is
// remembered before anything else happens (closedTabs.ts): a closed local
// workflow lives on only in "Recently closed", so a tab whose entry this
// browser cannot keep is asked about before it closes, together with the
// tabs whose work is not stored where it lives. One question names them and
// offers to save them, close them anyway or keep them open. A message then
// names what closed and brings it back. Loaded the first time a tab closes.

import type { TFunction } from 'i18next';
import { choiceDialog, confirmDialog } from '../../state/dialogs';
import { dismissNotification, toast } from '../../state/notifications';
import { getRuns, isActiveRun, isRunOf } from '../../state/runs';
import type { BrowserStorageScope } from '../../utils/browserStorageScope';
import { shownWorkflowName } from '../../utils/workflowNaming';
import { getClosedTabs, subscribeClosedTabs, type ClosedTab } from './closedTabs';
import { rememberClosedTabs, removeClosedTabs } from './closedTabWrites';
import { closeTabsMessage } from './closeTabsMessage';
import { workflowDocuments } from './documents';
import { isSubstantiveDraft, type OpenWorkflow } from './openWorkflow';
import { isStored, needsAttention, type TabSaveState } from './saveState';
import '../../i18n/locales/en-surfaces/workflowTabs';

/** How long the Undo of a batch close is offered. */
export const CLOSE_UNDO_MS = 10_000;

/** The most lines the question lists; beyond that the last line counts the rest. */
export const CLOSE_LIST_MAX = 8;

/** A tab of a batch being closed whose work would be lost. */
export interface UnsavedTab {
  name: string;
  state: TabSaveState;
  /** This browser cannot keep its Recently closed entry. */
  unkept: boolean;
}

/** What is wrong with one tab, as a line of the question says it. */
function stateKey(tab: UnsavedTab, copies: boolean): string | undefined {
  switch (tab.state) {
    case 'error': return copies ? 'localError' : 'cloudError';
    case 'conflict': return copies ? 'localConflict' : 'conflict';
    case 'gone': return 'gone';
    case 'signedOut': return 'signedOut';
    case 'pending':
    case 'saving':
      if (!copies) return 'cloudError';
  }
  return tab.unkept ? 'unkept' : undefined;
}

/** The tabs one per line, at most CLOSE_LIST_MAX; each with its state when not all tabs share one. */
function listed(intro: string, unsaved: readonly UnsavedTab[], t: TFunction, copies: boolean) {
  const keys = unsaved.map(tab => stateKey(tab, copies));
  const differ = keys.some(key => key !== keys[0]);
  const shown = unsaved.length > CLOSE_LIST_MAX ? CLOSE_LIST_MAX - 1 : unsaved.length;
  const lines = unsaved.slice(0, shown).map((tab, index) => ({
    name: tab.name,
    state: differ && keys[index] ? t(`workflowTabs.close.state.${keys[index]}`) : undefined,
  }));
  const rest = unsaved.length - shown;
  return closeTabsMessage(intro, lines, rest ? t('workflowTabs.close.more', { count: rest }) : undefined);
}

/** Save what can be saved and then close (a copy for this computer, the cloud row or a copy of it), or close and lose it. */
export type CloseAnswer = 'save' | 'discard';

/**
 * One question for the tabs of a batch whose work would be lost, named. It
 * resolves to what to do with them, or null to keep every tab of the batch.
 * With `copies` the only way to keep them is a copy downloaded to this
 * computer: local workflows, and what this browser cannot keep once closed.
 * Work that nothing can save (no account is signed in) can only be kept open
 * or discarded.
 */
export async function askBeforeClosing(unsaved: readonly UnsavedTab[], t: TFunction, copies: boolean): Promise<CloseAnswer | null> {
  if (unsaved.length === 0) return 'discard';
  const one = unsaved.length === 1 ? unsaved[0] : null;
  const title = one ? t('workflowTabs.close.titleOne', { name: one.name }) : t('workflowTabs.close.titleMany', { count: unsaved.length });
  if (unsaved.every(tab => tab.state === 'signedOut')) {
    const ok = await confirmDialog({
      title,
      message: one ? t('workflowTabs.close.signedOutOne') : listed(t('workflowTabs.close.signedOutMany'), unsaved, t, copies),
      confirmLabel: t('workflowTabs.close.discard'),
      tone: 'danger',
    });
    return ok ? 'discard' : null;
  }
  const allRefused = unsaved.every(tab => tab.state === 'error');
  const message = copies
    ? (one ? t(allRefused ? 'workflowTabs.close.localErrorOne' : 'workflowTabs.close.unkeptOne')
      : listed(t(allRefused ? 'workflowTabs.close.localErrorMany' : 'workflowTabs.close.unkeptMany'), unsaved, t, copies))
    : one ? t(one.state === 'conflict' ? 'workflowTabs.close.conflictOne'
      : one.state === 'gone' ? 'workflowTabs.close.goneOne'
        // The tab of a shared workflow whose work the session does not hold:
        // the same words its mark carries.
        : one.state === 'unsent' ? 'collab.tabUnsent' : 'workflowTabs.close.cloudErrorOne')
      : listed(t('workflowTabs.close.cloudMany'), unsaved, t, copies);
  return choiceDialog<CloseAnswer | 'cancel'>({
    title,
    message,
    choices: [
      { value: 'discard', label: copies ? t('workflowTabs.close.closeAnyway') : t('workflowTabs.close.discard') },
      { value: 'cancel', label: t('common.cancel') },
      { value: 'save', label: copies ? t('workflowTabs.close.saveCopy') : t('common.save'), primary: true },
    ],
  }).then(answer => (answer === 'cancel' ? null : answer));
}

let entryCount = 0;
function entryKey(id: string, now: number): string {
  entryCount += 1;
  return `${id}:${now}:${entryCount}`;
}

/** What the editor lends closing and reopening. */
export interface TabCloseHost {
  /** The open tabs, in strip order, as last rendered. */
  workflows: readonly OpenWorkflow[];
  scope: BrowserStorageScope;
  t: TFunction;
  /** The cloud editor, whose tabs are saved to cloud rows; otherwise they are stored in this browser. */
  cloud: boolean;
  /** Whether the tab's work is stored now: read after a flush, not from the last render. */
  saveStateOf(id: string): TabSaveState;
  /** A cloud row exists for this tab, which reopening opens by its id. */
  isCloudRow(id: string): boolean;
  /**
   * Lets a save that waits finish, or saves a tab whose work would be lost:
   * a copy for this computer (always, for a tab this browser cannot keep once
   * closed), the cloud row, or a cloud copy.
   */
  save(wf: OpenWorkflow, state: TabSaveState, unkept: boolean): Promise<void>;
  /** Whether `save` keeps a tab in this state as a copy downloaded to this computer. */
  keptAsDownload(state: TabSaveState, unkept: boolean): boolean;
  /** Downloads several tabs as one file, as `save` would download each of them. */
  saveCopies(workflows: readonly OpenWorkflow[]): Promise<void>;
  /** Removes the tabs from the strip. */
  close(ids: readonly string[]): void;
  /** Opens remembered tabs again at their places. */
  reopen(entries: readonly ClosedTab[]): void | Promise<void>;
}

/**
 * Closes the tabs `ids`. A pending save is written first and what closes is
 * remembered; a tab whose work is safe (stored where it lives, and, if it
 * holds a workflow, kept in "Recently closed") closes without a question. One
 * question names the others. A message says what closed and brings it back.
 */
export async function closeWorkflowTabs(ids: readonly string[], host: TabCloseHost): Promise<void> {
  const closing = new Set(ids);
  const positions = new Map(host.workflows.map((wf, index) => [wf.id, index]));
  let tabs = host.workflows.filter(wf => closing.has(wf.id));
  if (tabs.length === 0) return;
  // What waits to be written (the local tabs, the camera) is written now, and
  // a cloud save that is on its way is finished before anything is asked.
  workflowDocuments.flush();
  const settling = tabs.filter(wf => {
    const state = host.saveStateOf(wf.id);
    return !isStored(state) && !needsAttention(state);
  });
  if (settling.length) await Promise.allSettled(settling.map(wf => host.save(wf, host.saveStateOf(wf.id), false)));

  const now = Date.now();
  const entries = new Map<string, ClosedTab>(tabs.map(wf => {
    const content = !host.isCloudRow(wf.id);
    return [wf.id, {
      key: entryKey(wf.id, now),
      id: wf.id,
      name: wf.name || host.t('common.untitled'),
      index: positions.get(wf.id) ?? 0,
      viewport: workflowDocuments.viewport(wf.id),
      closedAt: now,
      content,
      ...(content ? { workflow: wf } : {}),
    }];
  }));
  // An untouched blank tab is not worth reopening later; the Undo of this batch brings back every tab.
  const remembered = tabs.filter(isSubstantiveDraft).map(wf => entries.get(wf.id)!);
  const notKept = rememberClosedTabs(remembered, host.scope);
  const unkept = new Set(tabs.filter(wf => notKept.has(entries.get(wf.id)!.key)).map(wf => wf.id));
  const forget = (closed: readonly OpenWorkflow[]) => removeClosedTabs(closed.map(wf => entries.get(wf.id)!.key), host.scope);

  // A local tab is safe once its entry is kept, whatever its last write did;
  // a cloud tab once its row holds it, and its entry is kept if it has one.
  const asking = tabs.filter(wf => unkept.has(wf.id) || (host.cloud && !isStored(host.saveStateOf(wf.id))));
  if (asking.length) {
    const copies = !host.cloud || asking.every(wf => unkept.has(wf.id) && isStored(host.saveStateOf(wf.id)));
    const answer = await askBeforeClosing(
      asking.map(wf => ({ name: wf.name || host.t('common.untitled'), state: host.saveStateOf(wf.id), unkept: unkept.has(wf.id) })),
      host.t, copies,
    );
    if (answer === null) {
      forget(tabs);
      return;
    }
    if (answer === 'save') {
      // Several copies for this computer are one download: a browser asks
      // about, or blocks, several downloads started at once.
      const downloads = new Set(asking.filter(wf => host.keptAsDownload(host.saveStateOf(wf.id), unkept.has(wf.id))));
      const archive = downloads.size > 1 ? host.saveCopies([...downloads]) : null;
      const outcomes = await Promise.allSettled(
        asking.map(wf => (archive && downloads.has(wf) ? archive : host.save(wf, host.saveStateOf(wf.id), unkept.has(wf.id)))),
      );
      // A tab whose save did not go through stays open, with its message:
      // a copy that could not be made, or a save that left its work
      // unstored (a cloud save that did not run), also for a tab whose entry
      // this browser cannot keep, which would otherwise be gone for good.
      const kept = new Set(asking.filter((wf, index) => outcomes[index].status === 'rejected'
        || (!downloads.has(wf) && !isStored(host.saveStateOf(wf.id)))).map(wf => wf.id));
      forget(tabs.filter(wf => kept.has(wf.id)));
      tabs = tabs.filter(wf => !kept.has(wf.id));
    }
  }
  if (tabs.length === 0) return;
  host.close(tabs.map(wf => wf.id));
  // A blank tab that nobody touched goes without a word.
  const only = tabs.length === 1 ? tabs[0] : null;
  if (only && !isSubstantiveDraft(only)) return;
  const batch = tabs.map(wf => entries.get(wf.id)!);
  const running = getRuns().some(run => isActiveRun(run) && tabs.some(wf => isRunOf(run, wf.id)));
  const toastId = `tabs-closed-${now}`;
  toast.info(only
    ? host.t('workflowTabs.closedOne', { name: shownWorkflowName(only.name ?? '') })
    : host.t('workflowTabs.closedMany', { count: tabs.length }), {
    id: toastId,
    ...(running && { message: host.t('workflowTabs.closedRunGoesOn') }),
    duration: CLOSE_UNDO_MS,
    actions: [{
      label: host.t(only ? 'workflowTabs.reopen' : 'common.undo'),
      dismiss: true,
      onClick: () => {
        removeClosedTabs(batch.map(entry => entry.key), host.scope);
        void host.reopen(batch);
      },
    }],
  });
  // Undo brings back the whole batch. Once one of its tabs is reopened (or
  // removed) on its own, that is no longer what Undo would do: the message goes.
  const listedKeys = () => new Set(getClosedTabs(host.scope).map(entry => entry.key));
  const listedNow = listedKeys();
  const watched = batch.filter(entry => listedNow.has(entry.key));
  if (watched.length === 0) return;
  const stopWatching = subscribeClosedTabs(() => {
    const listed = listedKeys();
    if (watched.every(entry => listed.has(entry.key))) return;
    stopWatching();
    clearTimeout(expiry);
    dismissNotification(toastId);
  });
  const expiry = setTimeout(stopWatching, CLOSE_UNDO_MS);
}
