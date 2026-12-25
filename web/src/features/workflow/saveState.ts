// What a tab says about where its work is. A tab whose work is stored shows
// nothing; one whose save is slow on its way shows a quiet mark; one whose
// work needs the person (the save failed, someone else saved a newer version,
// its cloud row was deleted, nobody is signed in to save it) shows the orange
// mark with the reason. So does a local tab whose workflow another window of
// the editor changed since this one read it: what the tab shows is not what
// this browser holds.
//
// The state is derived from what decides whether a tab is unsaved (dirtyIds:
// the stored content compared with the tab's) and from the save that is
// under way: the local write of this browser, or the tab's cloud save.

import { useEffect, useState } from 'react';
import type { TFunction } from 'i18next';
import type { CloudSaveState } from './cloudSaveQueue';
import type { SaveStatus } from './documents';

/**
 * - saved: stored (in this browser, or in the tab's cloud row)
 * - pending: an edit waits for its save, which starts by itself
 * - saving: a cloud save is on its way
 * - error: the save failed (this browser refused it, or the cloud did)
 * - conflict: someone else saved a newer version of the cloud row, or another
 *   window of the editor stored a newer version of the local workflow while
 *   this tab has changes of its own, which are not stored
 * - stale: another window of the editor stored a newer version of the local
 *   workflow; this tab has no change of its own, so nothing would be lost
 * - gone: the cloud row was deleted by someone else
 * - signedOut: a cloud editor without an account: kept in this browser only
 * - unsent: a tab a share link let this person into whose work the shared
 *   session does not hold. It is not 'pending': nothing starts by itself and
 *   nothing can be saved, since the row belongs to another team. Only being in
 *   the session, connected, sends it
 */
export type TabSaveState =
  'saved' | 'pending' | 'saving' | 'error' | 'conflict' | 'stale' | 'gone' | 'signedOut' | 'unsent';

export interface TabSave {
  state: TabSaveState;
  /**
   * Where the tab is stored: this computer, its cloud row, or (a workflow a
   * share link let this person into) the row of the team it belongs to.
   */
  where: 'local' | 'cloud' | 'shared';
  /** When what is stored was stored (ms since the epoch), when known. */
  savedAt?: number;
}

export const SAVED: TabSave = Object.freeze({ state: 'saved', where: 'local' });

/**
 * A local tab: stored once the write that follows an edit went through.
 * `elsewhere` when another window stored a newer version of the workflow.
 */
export function localSaveState(unsaved: boolean, status: SaveStatus, elsewhere = false): TabSaveState {
  if (elsewhere) return unsaved ? 'conflict' : 'stale';
  if (!unsaved) return 'saved';
  return status === 'error' ? 'error' : 'pending';
}

/** A cloud tab, from its save in the account's queue. */
export function cloudSaveState(state: CloudSaveState | undefined, signedOut: boolean): TabSaveState {
  if (signedOut) return 'signedOut';
  if (!state) return 'saved';
  if (state.phase === 'pending') return 'pending';
  if (state.phase !== 'error') return 'saving';
  return state.gone ? 'gone' : state.conflict ? 'conflict' : 'error';
}

/** The person has to act before this tab's work is safe: the orange mark, the question on close. */
export function needsAttention(state: TabSaveState): boolean {
  return state === 'error' || state === 'conflict' || state === 'gone' || state === 'signedOut' || state === 'unsent';
}

/** Nothing of the tab's own would be lost: it is stored, or it only lags behind what another window stored. */
export function isStored(state: TabSaveState): boolean {
  return state === 'saved' || state === 'stale';
}

/** The tab carries the orange mark: its work needs the person, or it does not show what is stored. */
export function marksTab(state: TabSaveState): boolean {
  return needsAttention(state) || state === 'stale';
}

/** A save shorter than this shows no mark at all. */
export const SAVING_MARK_DELAY_MS = 400;

/** True once the tab has been saving for SAVING_MARK_DELAY_MS without a break. */
export function useSavingMark(state: TabSaveState): boolean {
  const saving = state === 'saving';
  const [shown, setShown] = useState(false);
  useEffect(() => {
    if (!saving) {
      setShown(false);
      return;
    }
    const timer = setTimeout(() => setShown(true), SAVING_MARK_DELAY_MS);
    return () => clearTimeout(timer);
  }, [saving]);
  return saving && shown;
}

function formatSavedAt(at: number, language: string, now = Date.now()): string {
  const date = new Date(at);
  const sameDay = new Date(now).toDateString() === date.toDateString();
  return new Intl.DateTimeFormat(language, sameDay ? { timeStyle: 'short' } : { dateStyle: 'medium', timeStyle: 'short' })
    .format(date);
}

/** What the tab's tooltip says about its work: where it is stored and since when, or what is wrong. */
export function saveStateText(save: TabSave, t: TFunction, language: string, now = Date.now()): string {
  switch (save.state) {
    case 'pending':
    case 'saving':
      return t('workflowTabs.save.saving');
    case 'error':
      return t(save.where === 'local' ? 'workflowTabs.save.localError' : 'workflowTabs.save.cloudError');
    case 'conflict':
      return t(save.where === 'local' ? 'workflowTabs.save.localConflict' : 'workflowTabs.save.conflict');
    case 'stale':
      return t('workflowTabs.save.stale');
    case 'gone':
      return t('workflowTabs.save.gone');
    case 'signedOut':
      return t('workflowTabs.save.signedOut');
    case 'unsent':
      return t('collab.tabUnsent');
    default: {
      if (save.where === 'shared') return t('workflowTabs.save.savedShared');
      if (save.savedAt === undefined) {
        return t(save.where === 'local' ? 'workflowTabs.save.savedLocal' : 'workflowTabs.save.savedCloud');
      }
      const time = formatSavedAt(save.savedAt, language, now);
      return t(save.where === 'local' ? 'workflowTabs.save.savedLocalAt' : 'workflowTabs.save.savedCloudAt', { time });
    }
  }
}
