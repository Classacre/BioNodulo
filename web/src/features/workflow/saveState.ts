// What a tab says about where its work is. A tab whose work is stored shows
// nothing; one whose save is slow on its way shows a quiet mark; one whose
// work needs the person (the save failed, someone else saved a newer version,
// its cloud row was deleted, nobody is signed in to save it) shows the orange
// mark with the reason, and only such a tab asks before it closes.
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
 * - conflict: someone else saved a newer version of the cloud row
 * - gone: the cloud row was deleted by someone else
 * - signedOut: a cloud editor without an account: kept in this browser only
 */
export type TabSaveState = 'saved' | 'pending' | 'saving' | 'error' | 'conflict' | 'gone' | 'signedOut';

export interface TabSave {
  state: TabSaveState;
  /** Where the tab is stored: this computer, or its cloud row. */
  where: 'local' | 'cloud';
  /** When what is stored was stored (ms since the epoch), when known. */
  savedAt?: number;
}

export const SAVED: TabSave = Object.freeze({ state: 'saved', where: 'local' });

/** A local tab: stored once the write that follows an edit went through. */
export function localSaveState(unsaved: boolean, status: SaveStatus): TabSaveState {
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
  return state === 'error' || state === 'conflict' || state === 'gone' || state === 'signedOut';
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
      return t('workflowTabs.save.conflict');
    case 'gone':
      return t('workflowTabs.save.gone');
    case 'signedOut':
      return t('workflowTabs.save.signedOut');
    default: {
      if (save.savedAt === undefined) {
        return t(save.where === 'local' ? 'workflowTabs.save.savedLocal' : 'workflowTabs.save.savedCloud');
      }
      const time = formatSavedAt(save.savedAt, language, now);
      return t(save.where === 'local' ? 'workflowTabs.save.savedLocalAt' : 'workflowTabs.save.savedCloudAt', { time });
    }
  }
}
