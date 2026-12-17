// What the editor does as it starts: it moves the boot screen along and takes
// it away once the settings and the node catalogue have settled; on the
// desktop it offers a new version and joins the room of a bionodulo:// link;
// on a host of its own it reads the host's prerequisites, the queue and the
// history, and connects to the run events.
import { useEffect, useRef } from 'react';
import type { TFunction } from 'i18next';
import { closeEvents, connectEvents } from '../api/events';
import { getToken } from '../auth/authStorage';
import { refreshHostStatus } from '../features/issues/issuesStore';
import { useRunQueueBootstrap } from '../features/runs/useRunQueueBootstrap';
import { useDeepLinkJoin } from '../hooks/collab/useDeepLinkJoin';
import { useWorkflowMessages } from '../hooks/workflow/useWorkflowMessages';
import { bootDone, bootProgress } from '../state/bootLoader';
import { appWebSocketUrl } from '../utils/appBase';
import { offerUpdateOnStartup } from '../utils/appUpdate';

interface UpdateEvent {
  payload: { available: boolean; version?: string };
}
type ListenToShell = (event: string, handler: (event: UpdateEvent) => void) => Promise<() => void>;

export interface BootSequenceInput {
  settingsReady: boolean;
  catalogueLoaded: boolean;
  /** /api/config has answered (or its fallback is in place). */
  configResolved: boolean;
  editorMode: boolean;
  /** The hosted editor has restored the person's cloud tabs. */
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
   * hosted editor, the cloud tabs are restored. Until then an empty canvas
   * is not yet an empty workflow, and a template link waits.
   */
  openTabsKnown: boolean;
}

export function useBootSequence({
  settingsReady, catalogueLoaded, configResolved, editorMode, cloudRestored, hostFeaturesEnabled, authUserId, t,
}: BootSequenceInput): BootState {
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

  // A new desktop version is offered once per launch. The desktop shell checks
  // for it as it starts, before the backend is up, and says so with
  // "app:update-available"; outside the shell there is nothing to offer.
  useEffect(() => {
    const listen = (window as unknown as { __TAURI__?: { event?: { listen?: ListenToShell } } }).__TAURI__?.event?.listen;
    if (!listen) return;
    let cancelled = false;
    let unlisten: (() => void) | undefined;
    void listen('app:update-available', event => {
      if (event.payload.available && event.payload.version) void offerUpdateOnStartup(t);
    }).then(stop => {
      if (cancelled) stop();
      else unlisten = stop;
    });
    return () => {
      cancelled = true;
      unlisten?.();
    };
    // Deliberately once.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  useDeepLinkJoin();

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
      const token = getToken();
      return appWebSocketUrl('/ws', token ? `?token=${encodeURIComponent(token)}` : '');
    });
    return closeEvents;
  }, [authUserId, hostFeaturesEnabled]);

  return { openTabsKnown: configResolved && (!editorMode || cloudRestored) };
}
