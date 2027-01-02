// What the editor does as it starts: it shows the cloud account kept from the
// last start; it moves the boot screen along and takes it away once the
// settings and the node catalogue have settled; in the desktop app it starts
// the desktop's part (desktop/session.ts); on a host of its own it reads the
// host's prerequisites, the queue and the history, and connects to the run
// events.
import { useEffect, useLayoutEffect, useRef } from 'react';
import type { TFunction } from 'i18next';
import { closeEvents, connectEvents } from '../api/events';
import { collabToken } from '../api/remoteBase';
import { refreshHostStatus } from '../features/issues/issuesStore';
import { isDesktop } from '../desktop/host';
import { useRunQueueBootstrap } from '../features/runs/useRunQueueBootstrap';
import { showStoredAccount } from '../hooks/cloud/desktopOAuth';
import { useWorkflowMessages } from '../hooks/workflow/useWorkflowMessages';
import { bootDone, bootProgress } from '../state/bootLoader';
import { logError } from '../state/logging';
import { appWebSocketUrl } from '../utils/appBase';

export interface BootSequenceInput {
  settingsReady: boolean;
  catalogueLoaded: boolean;
  /** /api/config has answered (or its fallback is in place). */
  configResolved: boolean;
  editorMode: boolean;
  /** The hosted editor has restored the person's cloud tabs, or nobody is signed in who could have any. */
  cloudRestored: boolean;
  /**
   * The configuration is known and names this editor's own host (not the
   * hosted editor, and not a guest of someone else's host, who is refused
   * the host's status, queue and event stream).
   */
  hostFeaturesEnabled: boolean;
  /** A sign-in connects the event stream again, with the new token. */
  authUserId: string | undefined;
  t: TFunction;
}

/** How far the start has come, for what waits on it. */
export interface BootState {
  /**
   * The open tabs are the person's: the configuration is known and, in the
   * hosted editor, the cloud tabs are restored or nobody is signed in. Until then an empty canvas
   * is not yet an empty workflow, and a template link waits.
   */
  openTabsKnown: boolean;
}

export function useBootSequence({
  settingsReady, catalogueLoaded, configResolved, editorMode, cloudRestored, hostFeaturesEnabled, authUserId, t,
}: BootSequenceInput): BootState {
  // Read from this browser, so it does not wait for the configuration under
  // which the sign-in is renewed.
  useLayoutEffect(() => showStoredAccount(), []);

  // The boot screen (index.html) moves on as the settings and the catalogue
  // settle (both do even offline, so it never hangs on the backend).
  const bootDoneRef = useRef(false);
  useEffect(() => {
    bootProgress(settingsReady ? 70 : 55, t('boot.loadingSettings'));
  }, [settingsReady, t]);
  useEffect(() => {
    if (catalogueLoaded) bootProgress(90, t('boot.loadingNodes'));
  }, [catalogueLoaded, t]);
  useEffect(() => {
    if (bootDoneRef.current) return;
    if (settingsReady && catalogueLoaded) {
      bootDoneRef.current = true;
      bootProgress(100, t('boot.ready'));
      bootDone();
    }
  }, [settingsReady, catalogueLoaded, t]);

  // The update offer, bionodulo:// links and links to other sites, once per
  // launch. Loaded only in the desktop app.
  useEffect(() => {
    if (!isDesktop()) return;
    let stopped = false;
    let stop: (() => void) | undefined;
    import('../desktop/session')
      .then(({ startDesktopSession }) => {
        if (!stopped) stop = startDesktopSession(t);
      })
      .catch(error => logError('desktop.session', error));
    return () => {
      stopped = true;
      stop?.();
    };
    // Deliberately once.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // The host's prerequisites are listed in Issues, never announced at start.
  useEffect(() => {
    if (hostFeaturesEnabled) void refreshHostStatus();
  }, [hostFeaturesEnabled]);
  useRunQueueBootstrap(hostFeaturesEnabled);

  // The run events of this editor's host. The hosted editor has no such
  // socket (it is served statically), so it never connects rather than
  // retrying for ever; every attempt reads the current token.
  useWorkflowMessages();
  useEffect(() => {
    if (!hostFeaturesEnabled) return;
    connectEvents(() => {
      const token = collabToken(null);
      return appWebSocketUrl('/ws', token ? `?token=${encodeURIComponent(token)}` : '');
    });
    return closeEvents;
  }, [authUserId, hostFeaturesEnabled]);

  return { openTabsKnown: configResolved && (!editorMode || cloudRestored) };
}
