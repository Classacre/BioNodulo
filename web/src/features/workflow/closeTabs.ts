// Closing workflow tabs. A pending save is written first, so a tab whose
// work is stored closes without a question; one question names the others,
// and offers to save them, discard them or keep them open. What is closed is
// remembered (closedTabs.ts), and closing several tabs at once offers Undo.
// Loaded the first time a tab closes.

import type { TFunction } from 'i18next';
import { choiceDialog, confirmDialog } from '../../state/dialogs';
import { toast } from '../../state/notifications';
import type { BrowserStorageScope } from '../../utils/browserStorageScope';
import { forgetClosedTabs, rememberClosedTabs, type ClosedTab } from './closedTabs';
import { workflowDocuments } from './documents';
import type { OpenWorkflow } from './openWorkflow';
import { needsAttention, type TabSaveState } from './saveState';
import '../../i18n/locales/en-surfaces/workflowTabs';

/** How long the Undo of a batch close is offered. */
export const CLOSE_UNDO_MS = 10_000;

/** A tab of a batch being closed whose work is not stored. */
export interface UnsavedTab {
  name: string;
  state: TabSaveState;
}

/** Save what can be saved and then close (a copy for this computer, the cloud row or a copy of it), or close and lose it. */
export type CloseAnswer = 'save' | 'discard';

/**
 * One question for the tabs of a batch whose work is not stored, named. It
 * resolves to what to do with them, or null to keep every tab of the batch.
 * Work that nothing can save (no account is signed in) can only be kept open
 * or discarded.
 */
export async function askBeforeClosing(unsaved: readonly UnsavedTab[], t: TFunction): Promise<CloseAnswer | null> {
  if (unsaved.length === 0) return 'discard';
  const one = unsaved.length === 1 ? unsaved[0] : null;
  const names = unsaved.map(tab => tab.name).join(', ');
  const title = one ? t('workflowTabs.close.titleOne', { name: one.name }) : t('workflowTabs.close.titleMany', { count: unsaved.length });
  if (unsaved.every(tab => tab.state === 'signedOut')) {
    const ok = await confirmDialog({
      title,
      message: one ? t('workflowTabs.close.signedOutOne') : t('workflowTabs.close.signedOutMany', { names }),
      confirmLabel: t('workflowTabs.close.discard'),
      tone: 'danger',
    });
    return ok ? 'discard' : null;
  }
  const local = unsaved.some(tab => tab.state === 'error') && !unsaved.some(tab => tab.state !== 'error');
  const message = local
    ? (one ? t('workflowTabs.close.localErrorOne') : t('workflowTabs.close.localErrorMany', { names }))
    : one ? t(one.state === 'conflict' ? 'workflowTabs.close.conflictOne'
      : one.state === 'gone' ? 'workflowTabs.close.goneOne' : 'workflowTabs.close.cloudErrorOne')
      : t('workflowTabs.close.cloudMany', { names });
  return choiceDialog<CloseAnswer | 'cancel'>({
    title,
    message,
    choices: [
      { value: 'discard', label: local ? t('workflowTabs.close.closeAnyway') : t('workflowTabs.close.discard') },
      { value: 'cancel', label: t('common.cancel') },
      { value: 'save', label: local ? t('workflowTabs.close.saveCopy') : t('common.save'), primary: true },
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
  /** Whether the tab's work is stored now: read after a flush, not from the last render. */
  saveStateOf(id: string): TabSaveState;
  /** A cloud row exists for this tab, which reopening opens by its id. */
  isCloudRow(id: string): boolean;
  /** Saves a tab that cannot be stored where it lives: a copy for this computer, the cloud row, or a cloud copy. */
  save(wf: OpenWorkflow, state: TabSaveState): Promise<void>;
  /** Removes the tabs from the strip. */
  close(ids: readonly string[]): void;
  /** Opens remembered tabs again at their places. */
  reopen(entries: readonly ClosedTab[]): void | Promise<void>;
}

/**
 * Closes the tabs `ids`. A pending save is written first, so a tab that is
 * stored closes without a question; for those that are not, one question
 * names them all. A batch of several shows "Closed N tabs" with Undo.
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
    return state !== 'saved' && !needsAttention(state);
  });
  if (settling.length) await Promise.allSettled(settling.map(wf => host.save(wf, host.saveStateOf(wf.id))));
  const asking = tabs.filter(wf => host.saveStateOf(wf.id) !== 'saved');
  if (asking.length) {
    const answer = await askBeforeClosing(
      asking.map(wf => ({ name: wf.name || host.t('common.untitled'), state: host.saveStateOf(wf.id) })), host.t,
    );
    if (answer === null) return;
    if (answer === 'save') {
      await Promise.allSettled(asking.map(wf => host.save(wf, host.saveStateOf(wf.id))));
      // A tab whose save did not go through stays open, with its message.
      const kept = new Set(asking.filter(wf => host.saveStateOf(wf.id) !== 'saved').map(wf => wf.id));
      tabs = tabs.filter(wf => !kept.has(wf.id));
    }
  }
  if (tabs.length === 0) return;
  const now = Date.now();
  const entries: ClosedTab[] = tabs.map(wf => ({
    key: entryKey(wf.id, now),
    id: wf.id,
    name: wf.name || host.t('common.untitled'),
    index: positions.get(wf.id) ?? 0,
    viewport: workflowDocuments.viewport(wf.id),
    closedAt: now,
    ...(host.isCloudRow(wf.id) ? {} : { workflow: wf }),
  }));
  // An empty tab is not worth reopening later; the Undo of this batch brings back every tab.
  rememberClosedTabs(entries.filter((_, index) => tabs[index].nodes.length > 0), host.scope);
  host.close(tabs.map(wf => wf.id));
  if (tabs.length < 2) return;
  toast.info(host.t('workflowTabs.closedMany', { count: tabs.length }), {
    id: `tabs-closed-${now}`,
    duration: CLOSE_UNDO_MS,
    actions: [{
      label: host.t('common.undo'),
      dismiss: true,
      onClick: () => {
        forgetClosedTabs(entries.map(entry => entry.key), host.scope);
        void host.reopen(entries);
      },
    }],
  });
}
