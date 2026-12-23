import { useCallback, useEffect, useRef, useState } from 'react';
import type { NotificationRecord } from '../../../state/notifications';
import type { DoiTelemetry } from './DoiTelemetryPanel';

export type IslandMode = 'min' | 'peek' | 'full';

/** How long a peek stays open after the last event before folding back. */
const PEEK_QUIET_MS = 5000;
/** How long a finished AI build's result stays peeked before folding. */
const DONE_LINGER_MS = 8000;

// The full panel is not a dialog: the canvas stays usable beside it. Its
// Escape therefore comes through the editor's one Escape command, which only
// runs when no dialog or menu is open and no text field has the focus.
let foldFullIsland: (() => void) | null = null;

/** Folds the status island's full panel; false when it was not open. */
export function foldStatusIsland(): boolean {
  if (!foldFullIsland) return false;
  foldFullIsland();
  return true;
}

/**
 * The island's state machine. It rests as the pill (min); news peeks (a new
 * AI build stage, a new toast, a toast that changed kind or was shown again)
 * and folds back after a quiet spell, except a toast that stays until
 * dismissed; only the user opens the full panel, and once they have chosen a
 * state, events no longer move it.
 */
export function useIslandMode(
  notifications: NotificationRecord[],
  doi: DoiTelemetry | undefined,
  showDoi: boolean,
): { mode: IslandMode; expand: () => void; collapse: () => void } {
  const doiActive = Boolean(doi?.active);
  const [mode, setMode] = useState<IslandMode>('min');
  const userPinnedRef = useRef(false);
  const quietTimerRef = useRef<number | null>(null);

  const armQuietTimer = useCallback((ms: number) => {
    if (quietTimerRef.current !== null) window.clearTimeout(quietTimerRef.current);
    quietTimerRef.current = window.setTimeout(() => {
      quietTimerRef.current = null;
      setMode((m) => (m === 'peek' ? 'min' : m));
    }, ms);
  }, []);
  useEffect(() => () => {
    if (quietTimerRef.current !== null) window.clearTimeout(quietTimerRef.current);
  }, []);

  // New AI stage lines drive the peek state (never the full panel).
  const lastLineCountRef = useRef(doi?.lines.length ?? 0);
  useEffect(() => {
    const count = doi?.lines.length ?? 0;
    const grew = count > lastLineCountRef.current;
    lastLineCountRef.current = count;
    if (!grew) return;
    if (userPinnedRef.current) return; // the user chose a state; don't fight them
    setMode('peek');
    armQuietTimer(doiActive ? PEEK_QUIET_MS : DONE_LINGER_MS);
  }, [doi?.lines.length, doiActive, armQuietTimer]);

  // A finished build lingers a beat, then folds.
  useEffect(() => {
    if (doiActive || !doi || doi.lines.length === 0) return;
    if (userPinnedRef.current) return;
    armQuietTimer(DONE_LINGER_MS);
    return () => {
      if (quietTimerRef.current !== null) window.clearTimeout(quietTimerRef.current);
    };
  }, [doiActive, doi, armQuietTimer]);

  // New toasts peek too, and so does a toast updated in place into another
  // kind (a run that was in progress and has now failed), also when that
  // change brought it to the front past newer toasts, and a toast shown again
  // under its id (a second refused link): showing sets a new createdAt, an
  // update in place (progress, a new message) keeps it and stays quiet. The
  // newest toast is first in the list; one that only became first because the
  // toast in front of it went away is not news.
  const lastSeenRef = useRef<Map<string, { tone: string; createdAt: number }>>(new Map());
  useEffect(() => {
    const previous = lastSeenRef.current;
    const newest = notifications[0];
    const fresh = notifications.some((n) => !previous.has(n.id));
    const seen = newest ? previous.get(newest.id) : undefined;
    const changedKind = Boolean(newest && seen && seen.tone !== newest.tone);
    const repushed = Boolean(newest && seen && seen.createdAt !== newest.createdAt);
    lastSeenRef.current = new Map(notifications.map((n) => [n.id, { tone: n.tone, createdAt: n.createdAt }]));
    if (!newest || !(fresh || changedKind || repushed) || userPinnedRef.current || doiActive) return; // AI activity wins the peek slot
    setMode((m) => (m === 'min' ? 'peek' : m));
    if (newest.expiresAt === null) {
      if (quietTimerRef.current !== null) window.clearTimeout(quietTimerRef.current);
      quietTimerRef.current = null;
    } else {
      armQuietTimer(PEEK_QUIET_MS);
    }
  }, [notifications, doiActive, armQuietTimer]);

  // A peek whose lasting toast was dismissed or ran its actions folds away:
  // at once when nothing is left, after the usual quiet when an older,
  // timed toast is now the newest.
  useEffect(() => {
    if (mode !== 'peek' || showDoi) return;
    const newest = notifications[0];
    if (!newest) setMode('min');
    else if (newest.expiresAt !== null && quietTimerRef.current === null) armQuietTimer(PEEK_QUIET_MS);
  }, [mode, showDoi, notifications, armQuietTimer]);

  const expand = useCallback(() => {
    userPinnedRef.current = true;
    if (quietTimerRef.current !== null) window.clearTimeout(quietTimerRef.current);
    setMode('full');
  }, []);
  const collapse = useCallback(() => {
    userPinnedRef.current = true;
    setMode('min');
  }, []);

  // Escape folds a full panel (see foldStatusIsland).
  useEffect(() => {
    if (mode !== 'full') return;
    foldFullIsland = collapse;
    return () => {
      if (foldFullIsland === collapse) foldFullIsland = null;
    };
  }, [mode, collapse]);

  return { mode, expand, collapse };
}
